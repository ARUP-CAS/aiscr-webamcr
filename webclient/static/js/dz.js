const get_params = () => {
    if (typeof object_id !== 'undefined') {
        return { 'objectID': object_id };
    }
    return {}
};
const get_description = () => {
    if (typ_uploadu == 'upload') {
        return [dz_trans["descriptionUpload"]]; // Přiložte dokumentaci
    }
    if (typ_uploadu == 'nahradit') {
        return [dz_trans["descriptionNahradit"]]; // Přiložte aktualizovaný soubor
    }
    return "";
};

const ActionResultsEnum = {
    success: 0,
    duplicate: 1,
    reject: 2,
    error: 3,
    renamed: 4,
    duplicate_renamed: 4,
}

const ActionTypeEnum = {
    upload: 0,
    delete: 1,
}

const check_sidebar_state = () => {
    const width = screen.width;
    const app_wrapper = document.getElementById("app-sidebar-wrapper");
    if (app_wrapper) {
        const style = window.getComputedStyle(app_wrapper) || app_wrapper.currentStyle;
        const margin_left = style.marginLeft;
        return margin_left === "-300px"
    }
    return false;
}

const show_action_result_message = (file, result = ActionResultsEnum.success, message = "", action = ActionTypeEnum.upload) => {
    const collection = document.getElementsByClassName("message-container");
    if (collection.length > 0) {
        const sidebar_affected_class = check_sidebar_state() ? "app-alert-floating-file-upload-no-left-bar " : "";
        const message_container_element = collection[0];
        const alert_element = document.createElement("div");
        const sidebar_element_query = document.getElementsByClassName("app-sidebar-wrapper");
        const floating_class = sidebar_element_query.length > 0 ? "app-alert-floating-file-upload" : "app-alert-floating-file-upload-oznameni";
        const alert_common_classes = "alert alert-success alert-dismissible fade show app-alert-floating-file-upload";
        if (result === ActionResultsEnum.success) {
            const alert_status_class = "alert-success";
            alert_element.setAttribute("class", `${alert_status_class} ${alert_common_classes} ${floating_class} ${sidebar_affected_class}`);
        } else if (result === ActionResultsEnum.duplicate || result === ActionResultsEnum.renamed || result === ActionResultsEnum.duplicate_renamed) {
            const alert_status_class = "alert-warning";
            alert_element.setAttribute("class", `${alert_status_class} ${alert_common_classes} ${floating_class} ${sidebar_affected_class}`);
        } else if (result === ActionResultsEnum.reject || result === ActionResultsEnum.error) {
            const alert_status_class = "alert-danger";
            alert_element.setAttribute("class", `${alert_status_class} ${alert_common_classes} ${floating_class} ${sidebar_affected_class} ${message}`);
        }
        alert_element.setAttribute("role", "alert");
        if (action === ActionTypeEnum.upload) {
            if (result === ActionResultsEnum.success) {
                alert_element.textContent = `${dz_trans["alertsUploadSuccessfulPart1"]} ${file.name} ${dz_trans["alertsUploadSuccessfulPart2"]}`;
            } else if (result === ActionResultsEnum.duplicate || result === ActionResultsEnum.renamed || result === ActionResultsEnum.duplicate_renamed) {
                alert_element.textContent = message;
            } else if (result === ActionResultsEnum.reject) {
                alert_element.textContent = `${dz_trans["alertsUploadRejectPart1"]} ${file.name} ${dz_trans["alertsUploadRejectPart2"]}${message}`;
            } else if (result === ActionResultsEnum.error) {
                alert_element.textContent = `${dz_trans["alertsUploadErrorPart1"]} ${file.name} ${dz_trans["alertsUploadErrorPart2"]}${message}`;
            }
        } else if (action === ActionTypeEnum.delete) {
            if (result === ActionResultsEnum.success) {
                alert_element.textContent = `${dz_trans["alertsDeleteSuccessfulPart1"]} ${file.name} ${dz_trans["alertsDeleteSuccessfulPart2"]}`;
            } else if (result === ActionResultsEnum.error) {
                alert_element.textContent = `${dz_trans["alertsDeleteErrorPart1"]} ${file.name} ${dz_trans["alertsDeleteErrorPart2"]}`;
            }
        }
        const button_element = document.createElement("button");
        button_element.setAttribute('type', 'button');
        button_element.setAttribute('class', 'btn-close');
        button_element.setAttribute('data-bs-dismiss', 'alert');
        button_element.setAttribute('aria-label', 'Close');
        alert_element.appendChild(button_element);
        message_container_element.appendChild(alert_element);
    }
}

// Klíč v sessionStorage pro hlášky, které mají přežít záměrný reload stránky po uploadu.
const DZ_PENDING_MESSAGES_KEY = "dz_pending_messages";

// Uloží hlášku, aby se po reloadu stránky (queuecomplete) znovu zobrazila.
const store_pending_message = (file, result, message, action = ActionTypeEnum.upload) => {
    try {
        const pending = JSON.parse(sessionStorage.getItem(DZ_PENDING_MESSAGES_KEY) || "[]");
        pending.push({ name: file && file.name ? file.name : "", result, message, action });
        sessionStorage.setItem(DZ_PENDING_MESSAGES_KEY, JSON.stringify(pending));
    } catch (e) {
        // sessionStorage nemusí být dostupné (např. privátní režim) – hlášku prostě neuchováme.
    }
};

// Znovu zobrazí a vyprázdní hlášky uložené před reloadem stránky.
const show_pending_messages = () => {
    let pending = [];
    try {
        pending = JSON.parse(sessionStorage.getItem(DZ_PENDING_MESSAGES_KEY) || "[]");
        sessionStorage.removeItem(DZ_PENDING_MESSAGES_KEY);
    } catch (e) {
        return;
    }
    pending.forEach((m) => show_action_result_message({ name: m.name }, m.result, m.message, m.action));
};

// Formáty, které prohlížeč neumí zobrazit v <img>, a Dropzone pro ně proto nevytvoří náhled v prohlížeči.
const isBrowserUndecodableImage = (file) => {
    const type = (file.type || "").toLowerCase();
    const name = (file.name || "").toLowerCase();
    return ["image/tiff", "image/heic", "image/heif"].includes(type)
        || ["tif", "tiff", "heic", "heif"].some((extension) => name.endsWith("." + extension));
};

// Klientská kontrola rozměru fotografií PAS (limit musí odpovídat core.image_dimensions.PAS_MAX_IMAGE_SIDE_PX; server ho
// kontroluje vždy znovu). Rozměr se čte přímo z hlavičky souboru, obraz se v prohlížeči nedekóduje, takže kontrola
// nezatěžuje paměť ani u velmi velkých fotografií. Při nerozpoznaném formátu nebo chybě čtení se soubor nechá projít
// a rozhodne server.
const readFileBytes = (file, start, length) => new Promise((resolve, reject) => {
    const end = Math.min(file.size, start + length);
    if (start >= end) {
        resolve(new DataView(new ArrayBuffer(0)));
        return;
    }
    const reader = new FileReader();
    reader.onload = () => resolve(new DataView(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(file.slice(start, end));
});

const fourCC = (view, offset) => String.fromCharCode(
    view.getUint8(offset), view.getUint8(offset + 1), view.getUint8(offset + 2), view.getUint8(offset + 3));

const jpegImageSize = async (file) => {
    let pos = 2;
    for (let i = 0; i < 500; i++) {
        const head = await readFileBytes(file, pos, 10);
        if (head.byteLength < 4 || head.getUint8(0) !== 0xFF) {
            return null;
        }
        const marker = head.getUint8(1);
        if (marker === 0xFF) {
            pos += 1;
        } else if (marker === 0x01 || marker === 0xD8 || (marker >= 0xD0 && marker <= 0xD7)) {
            pos += 2;
        } else if (marker >= 0xC0 && marker <= 0xCF && marker !== 0xC4 && marker !== 0xC8 && marker !== 0xCC) {
            return head.byteLength >= 9 ? [head.getUint16(7), head.getUint16(5)] : null;
        } else if (marker === 0xDA) {
            return null;
        } else {
            pos += 2 + head.getUint16(2);
        }
    }
    return null;
};

const pngImageSize = async (file) => {
    const head = await readFileBytes(file, 0, 24);
    return head.byteLength >= 24 && fourCC(head, 12) === "IHDR" ? [head.getUint32(16), head.getUint32(20)] : null;
};

const tiffImageSize = async (file) => {
    const header = await readFileBytes(file, 0, 8);
    if (header.byteLength < 8) {
        return null;
    }
    const little = header.getUint8(0) === 0x49;
    let offset = header.getUint32(4, little);
    let width = 0;
    let height = 0;
    const seen = new Set();
    let totalEntries = 0;
    while (offset && !seen.has(offset) && seen.size < 1000) {
        seen.add(offset);
        const countView = await readFileBytes(file, offset, 2);
        if (countView.byteLength < 2) {
            break;
        }
        const count = countView.getUint16(0, little);
        totalEntries += count;
        if (totalEntries > 1000000) {
            return null;  // stejný souhrnný strop záznamů jako na serveru (core.image_dimensions)
        }
        const ifd = await readFileBytes(file, offset + 2, 12 * count + 4);
        if (ifd.byteLength < 12 * count + 4) {
            break;
        }
        for (let i = 0; i < count; i++) {
            const entry = 12 * i;
            const tag = ifd.getUint16(entry, little);
            const type = ifd.getUint16(entry + 2, little);
            if ((tag !== 256 && tag !== 257) || ifd.getUint32(entry + 4, little) !== 1 || (type !== 3 && type !== 4)) {
                continue;
            }
            const value = type === 3 ? ifd.getUint16(entry + 8, little) : ifd.getUint32(entry + 8, little);
            if (tag === 256) {
                width = Math.max(width, value);
            } else {
                height = Math.max(height, value);
            }
        }
        offset = ifd.getUint32(12 * count, little);
    }
    return width && height ? [width, height] : null;
};

// Projde boxy ISO BMFF v rozsahu <start, end) a vrátí je jako {type, begin, end}.
const isoBoxes = (view, start, end) => {
    const boxes = [];
    let pos = start;
    while (pos + 8 <= end) {
        let size = view.getUint32(pos);
        let header = 8;
        if (size === 1) {
            if (pos + 16 > end) {
                break;
            }
            size = view.getUint32(pos + 8) * 4294967296 + view.getUint32(pos + 12);
            header = 16;
        } else if (size === 0) {
            size = end - pos;
        }
        if (size < header || pos + size > end) {
            break;
        }
        boxes.push({type: fourCC(view, pos + 4), begin: pos + header, end: pos + size});
        pos += size;
    }
    return boxes;
};

const heifImageSize = async (file) => {
    let pos = 0;
    for (let i = 0; i < 64 && pos < file.size; i++) {
        const head = await readFileBytes(file, pos, 16);
        if (head.byteLength < 8) {
            return null;
        }
        let size = head.getUint32(0);
        const type = fourCC(head, 4);
        if (size === 1 && head.byteLength >= 16) {
            size = head.getUint32(8) * 4294967296 + head.getUint32(12);
        } else if (size === 0) {
            size = file.size - pos;
        }
        if (size < 8) {
            return null;
        }
        if (type === "meta") {
            if (size > 16 * 1024 * 1024) {
                return null;
            }
            const meta = await readFileBytes(file, pos, size);
            let width = 0;
            let height = 0;
            for (const iprp of isoBoxes(meta, 12, meta.byteLength).filter(b => b.type === "iprp")) {
                for (const ipco of isoBoxes(meta, iprp.begin, iprp.end).filter(b => b.type === "ipco")) {
                    for (const ispe of isoBoxes(meta, ipco.begin, ipco.end).filter(b => b.type === "ispe")) {
                        if (ispe.end - ispe.begin >= 12) {
                            width = Math.max(width, meta.getUint32(ispe.begin + 4));
                            height = Math.max(height, meta.getUint32(ispe.begin + 8));
                        }
                    }
                }
            }
            return width && height ? [width, height] : null;
        }
        pos += size;
    }
    return null;
};

// Vrátí [šířka, výška] podle hlavičky souboru, nebo null, pokud formát nelze rozpoznat.
const imageSizeFromHeader = async (file) => {
    const head = await readFileBytes(file, 0, 12);
    if (head.byteLength < 12) {
        return null;
    }
    if (head.getUint8(0) === 0xFF && head.getUint8(1) === 0xD8) {
        return jpegImageSize(file);
    }
    if (head.getUint32(0) === 0x89504E47) {
        return pngImageSize(file);
    }
    const magic = fourCC(head, 0);
    if (magic === "II*\u0000" || magic === "MM\u0000*") {
        return tiffImageSize(file);
    }
    if (fourCC(head, 4) === "ftyp") {
        return heifImageSize(file);
    }
    return null;
};

// Callback ``accept`` Dropzone pro PAS: soubor s některou stranou delší než limit se odmítne ještě před odesláním.
const pasImageSizeAccept = (file, done) => {
    imageSizeFromHeader(file).then((size) => {
        if (size && Math.max(size[0], size[1]) > max_image_side_px) {
            done(dz_trans["imageTooLarge"].replace("{max}", max_image_side_px));
        } else {
            done();
        }
    }).catch(() => done());
};

window.onload = function () {
    // Nejprve obnov hlášky (zejména chyby), které vznikly před reloadem po předchozím uploadu.
    show_pending_messages();
    const xhttp = new XMLHttpRequest();
    const csrfcookie = function () {
        let cookieValue = null,
            name = 'csrftoken';
        if (document.cookie && document.cookie !== '') {
            let cookies = document.cookie.split(';');
            for (let i = 0; i < cookies.length; i++) {
                const cookie = cookies[i].trim();
                if (cookie.substring(0, name.length + 1) == (name + '=')) {
                    cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                    break;
                }
            }
        }
        return cookieValue;
    };
    const currentLocation = window.location.pathname;
    let acceptFile = null;
    let RejectedFileMessage = null;
    if (currentLocation.includes("soubor/nahrat/pas/")) {
        acceptFile = "image/jpeg, " +
            "image/png, " +
            "image/tiff, " +
            "image/heic, " +
            "image/heif"
        RejectedFileMessage = reject_dict["rejected_pas"]
    } else if (currentLocation.includes("soubor/nahrat/dokument/")) {
        acceptFile = "image/jpeg, " +
            "image/png, " +
            "image/tiff, " +
            "image/svg+xml, " +
            "text/plain, " +
            "application/pdf, " +
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, " +
            "text/csv"
        RejectedFileMessage = reject_dict["rejected_dokument"]
    } else if (currentLocation.includes("soubor/nahrat/model3d/")) {
        acceptFile = "image/jpeg, " +
            "image/png, " +
            "image/tiff, " +
            "image/svg+xml, " +
            "application/pdf, " +
            "application/zip, " +
            "application/zip-compressed, " +
            "application/x-zip-compressed, " +
            "application/vnd.rar, " +
            "application/x-rar, " +
            "application/x-rar-compressed, " +
            "application/x-compressed," +
            "application/x-7z-compressed,"+
            ".rar,"+
            ".7z"
        RejectedFileMessage = reject_dict["rejected_dokument_model"]
    } else {
        acceptFile = "image/jpeg, " +
            "image/png, " +
            "image/tiff, " +
            "image/heic, " +
            "image/heif, " +
            "image/svg+xml, " +
            "image/bmp, " +
            "image/gif, " +
            "application/zip, " +
            "application/zip-compressed, " +
            "application/x-zip-compressed, " +
            "application/vnd.rar, " +
            "application/x-rar, " +
            "application/x-rar-compressed, " +
            "application/x-7z-compressed, " +
            "application/x-compressed," +
            "application/pdf, " +
            "application/msword, " +
            "application/vnd.ms-excel, " +
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document, " +
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, " +
            "text/plain, " +
            "text/csv, " +
            "application/rtf, " +
            "application/vnd.oasis.opendocument.text, " +
            "application/vnd.oasis.opendocument.spreadsheet, "
            ".rar, "+
            ".7z "
        RejectedFileMessage = reject_dict["rejected_all"]
    }
    const isPas = currentLocation.includes("soubor/nahrat/pas/");
    const dropzoneOptions= {
        dictDefaultMessage: get_description(),
        acceptedFiles: acceptFile,
        dictInvalidFileType: RejectedFileMessage,
        dictCancelUpload: dz_trans["cancelUpload"],
        dictFileTooBig: dz_trans["fileTooBig"],
        dictCancelUploadConfirmation: dz_trans["cancelUploadConfirm"],
        dictMaxFilesExceeded:  dz_trans["maxFilesExceeded"],
        dictRemoveFile: dz_trans["removeFile"],
        maxFilesize: 250, // MB
        maxFiles: maxFiles,
        addRemoveLinks: addRemoveLinks,
        parallelUploads: 1,
        timeout: 10000000,
        init: function () {
            this.on("success", function (file, response) {
                file.id = response.id;
                if (file.previewElement) {
                    const b = file.previewElement.querySelector("[data-dz-remove]");
                    if (b) b.innerText = dz_trans["removeFile"];
                }
                let result = null;
                let message = "";
                if (response.duplicate && response.file_renamed) {
                    result = ActionResultsEnum.duplicate_renamed;
                    message = `${response.duplicate} ${response.file_renamed}`;
                } else if (response.renamed) {
                    result = ActionResultsEnum.renamed;
                    message = response.file_renamed;
                } else if (response.duplicate) {
                    result = ActionResultsEnum.duplicate;
                    message = response.duplicate;
                } else {
                    result = ActionResultsEnum.success;
                }
                if (result !== ActionResultsEnum.success) {
                    show_action_result_message(file, result, message);
                } else {
                    show_action_result_message(file, result, message);
                }
            });
            this.on("addedfile", function (file) {
                toggleButtonsDisabled(true);
                updateRemoveLocks();
                const btn = file.previewElement.querySelector("[data-dz-remove]");

                //přepíše tlačítko delete
                if(btn){
                    const clone = btn.cloneNode(true);
                    btn.parentNode.replaceChild(clone, btn);

                    const setBtnText = () => { // nastavení textu tlačítka delete pod ikonou souboru
                        if (file.status === Dropzone.UPLOADING) {
                            clone.innerText = dz_trans["cancelUpload"];     // cancel během uploadu
                        } else if (file.id) {
                            clone.innerText = dz_trans["removeFile"];       // smazat ze serveru
                        } else {
                            clone.innerText = dz_trans["removeFile"];       // ještě bez id = jen odstranit z UI
                        }
                    };

                    setBtnText();
                                    
                    //vloží událost na tlačítko delete
                    clone.addEventListener("click", (e) => {
                        e.preventDefault();
                        e.stopPropagation();

                        if (file.status === Dropzone.UPLOADING) {  //mazání souboru při uploadu                            
                            this.cancelUpload(file);
                            this.removeFile(file); // odstraní z UI po zrušení                            
                            return;
                        }

                        if (!file.id) {  //mazání souboru ve frontě
                            this.removeFile(file);
                            return;
                        }

                        toggleAllLocked(true);
                        btn.style.pointerEvents = "none";
                        clone.innerText = dz_trans["removingFile"];

                        const xhttp = new XMLHttpRequest();
                        xhttp.open("POST", "/soubor/smazat-DZ/" + typ_vazby + "/" + object_id + "/" + file.id);
                        xhttp.setRequestHeader("Content-type", "application/x-www-form-urlencoded");
                        xhttp.setRequestHeader('X-CSRFToken', csrfcookie());
                        xhttp.onreadystatechange = () => {
                            if (xhttp.readyState === XMLHttpRequest.DONE) {
                                if (xhttp.status === 200) {
                                    show_action_result_message(file, ActionResultsEnum.success, "success", ActionTypeEnum.delete);
                                    //smaže ikonu až po fyzickém smazání na serveru
                                    this.removeFile(file);
                                } else {
                                    show_action_result_message(file, ActionResultsEnum.error, "error", ActionTypeEnum.delete);
                                    btn.style.pointerEvents = "auto";
                                    setBtnText();
                                }
                                toggleAllLocked(false);
                            }
                        };

                        xhttp.send("dropzone=true");
                    });
                }
            });
            this.on("processing", function (file) {
                 updateRemoveLocks(); 
            });
            this.on("queuecomplete", function () {
                 toggleButtonsDisabled(false);
                 updateRemoveLocks(); 
                 //po dokončení kompletního nahrání všech souborů, pro jistotu provedeme reload stránky, aby bylo jasné co se opravdu nahrálo a co ne
                setTimeout(() => {
                    location.reload();
                }, 1000);
            });
            this.on("sending", function (file, xhr, formData) {
                // Oznámení je anonymní flow — pokud se uživatel mezitím přihlásil v jiném okně,
                // Django rotuje CSRF cookie a token zapsaný v HTML formuláři by již nesouhlasil.
                // Dropzone kopíruje hidden inputy do formData až po této události
                // (v _addFormElementData), proto musíme přepsat hodnotu v DOMu.
                if (currentLocation.startsWith("/oznameni/")) {
                    const token = csrfcookie();
                    const input = uploader.querySelector('input[name="csrfmiddlewaretoken"]');
                    if (token && input) input.value = token;
                }
                // před odesláním: ještě povol cancel (tlačítko nezamykáme)
                file._awaitingServerResponseAfterUpload = false;
                updateRemoveLocks();

                // po doodeslání dat (progress 100%), ale před odpovědí serveru:
                xhr.upload.addEventListener("loadend", () => {
                    file._awaitingServerResponseAfterUpload = true;
                    updateRemoveLocks();   // teď zamkni tlačítko u tohoto uploadovaného souboru
                }, { once: true });
            });

            this.on("complete", function(file) {
                file._awaitingServerResponseAfterUpload = false;
                updateRemoveLocks();
            });

            this.on("removedfile", function() { updateRemoveLocks(); });

        },
        error: function (file, response) {
            if (response === this.options.dictThumbnailError && isBrowserUndecodableImage(file)) {
                // Prohlížeč neumí dekódovat TIFF a HEIC/HEIF pro náhled v prohlížeči. Dropzone to hlásí jako chybu,
                // ale nahrání se nesmí zrušit: server soubor přijme a náhled vytvoří sám. U ostatních formátů
                // (JPEG, PNG...) chyba náhledu dál znamená poškozený obrázek a zobrazí se uživateli.
                return;
            }
            console.log(response);
            // Hlášku uložíme do sessionStorage, aby přežila záměrný reload stránky v queuecomplete
            // a uživatel chybu viděl i po něm.
            if (Array.isArray(response) && response.includes('reject')) {
                show_action_result_message(file, ActionResultsEnum.reject, response);
                store_pending_message(file, ActionResultsEnum.reject, response);
            }
            else if (response.hasOwnProperty("error")) {
                show_action_result_message(file, ActionResultsEnum.error, response.error);
                store_pending_message(file, ActionResultsEnum.error, response.error);
            } else {
                show_action_result_message(file, ActionResultsEnum.error, response);
                store_pending_message(file, ActionResultsEnum.error, response);
            }

            this.removeFile(file);

        },
        params: get_params(),
    };
    if (isPas) {
        // Jen PAS: příliš velkou fotografii odmítnout ještě před odesláním na server.
        dropzoneOptions.accept = pasImageSizeAccept;
    }
    const uploader = document.querySelector('#my-awesome-dropzone');
    newDropzone = new Dropzone(uploader, dropzoneOptions);
    //vloží do dropzone soubory, které už byly nahrány dříve
    let mock = [];
    if (mock_str) {
        try {
            mock = JSON.parse(mock_str);
        } catch(e) {            
            mock = [];
        }
    }
    mock.forEach(file => {
        let mockFile = {
            name: file.name,
            size: file.size,
            id: file.id, // Přidání ID pro mazání
            accepted: true
        };
        newDropzone.emit("addedfile", mockFile);        
        //stažení ikony souboru ze serveru
        newDropzone.emit("thumbnail", mockFile, "/soubor/stahnout-nahled-DZ/" + typ_vazby + "/" + object_id + "/" + file.id + "?v=" + encodeURIComponent(file.thumbnail_version || ""));
        mockFile.status = Dropzone.SUCCESS;
        mockFile.upload = { progress: 100, total: mockFile.size, bytesSent: mockFile.size };
        newDropzone.files.push(mockFile);

        if (mockFile.previewElement) {
            mockFile.previewElement.classList.add("dz-success", "dz-complete");
            mockFile.previewElement.classList.remove("dz-processing");
            const prog = mockFile.previewElement.querySelector(".dz-progress");
            if (prog) prog.style.display = "none"; 
        }
        toggleButtonsDisabled(false);
        updateRemoveLocks(); 
    });

    //zablokuje všechna tlačítka mazání
    function toggleFileRemoving(lock) {
        $("[data-dz-remove]").css({
            "pointer-events": lock ? "none" : "auto",
            "opacity": lock ? "0.4" : "1"
        });
    }

    //zablokuje jedno tlačítko mazání
    function toggleRemoveLockForFile(file, lock) {
        if (!file.previewElement) return;
        $(file.previewElement).find("[data-dz-remove]").css({
            "pointer-events": lock ? "none" : "auto",
            "opacity": lock ? "0.4" : "1"
        });
    }

    // blokuje mazání souborů podle zadaných podmínek
    function updateRemoveLocks() {
        // je teď nějaký soubor aktivně uploadovaný?
        const hasUploading = newDropzone.getUploadingFiles().length > 0; // používá interní statusy :contentReference[oaicite:0]{index=0}

        newDropzone.files.forEach(f => {
            // 1) soubory čekající ve frontě (ADDED/QUEUED): vždy povolit odstranit z fronty
            if (f.status === Dropzone.ADDED || f.status === Dropzone.QUEUED) {
            toggleRemoveLockForFile(f, false);
            return;
            }

            // 2) soubor uploadovaný: zamykáme jen když už je doodesláno a čeká se na odpověď
            if (f.status === Dropzone.UPLOADING) {
            toggleRemoveLockForFile(f, !!f._awaitingServerResponseAfterUpload);
            return;
            }

            // 3) už uploadnuté soubory (mají id): během uploadu jiného souboru je zamknout (aby nešel server delete)
            if (f.id && hasUploading) {
            toggleRemoveLockForFile(f, true);
            return;
            }

            // 4) jinak povolit
            toggleRemoveLockForFile(f, false);
        });
    }

    //zablokuje vše - nahrávání,  mazání a tlačítka
    function toggleAllLocked(lock) {
        toggleButtonsDisabled(lock)
        lock ? newDropzone.disable() : newDropzone.enable();
        toggleFileRemoving(lock);
    }
    //zablokuje tlačítka
    function toggleButtonsDisabled(lock) {
        const submitButton = $(".btn-disable-when-running-upload");
        submitButton
            .prop("disabled", lock)
            .toggleClass("disabled", lock);
    }

};
