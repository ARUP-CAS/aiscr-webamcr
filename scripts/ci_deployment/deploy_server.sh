#!/bin/bash

print_d1() {
    echo "----------------"
    echo "${1}" | tee -a "${logfilepath}"
    echo "----------------"
}

image_matches() {
    case "$1" in
        "${expected_image}"|"${expected_image}"@*) return 0 ;;
        "docker.io/${expected_image}"|"docker.io/${expected_image}"@*) return 0 ;;
        *) return 1 ;;
    esac
}

docker_timed() {
    local limit="$1" output errors status
    shift
    output=$(mktemp) || return 1
    errors=$(mktemp) || { rm -f -- "${output}"; return 1; }
    timeout --kill-after=2s "${limit}s" sudo docker "$@" > "${output}" 2> "${errors}"
    status=$?
    cat "${errors}" >&2
    if [ "${status}" -eq 0 ]; then
        cat "${output}" || status=$?
    fi
    rm -f -- "${output}" "${errors}"
    return "${status}"
}

# Swarm převede úlohu s healthcheckem do stavu Running až po výsledku healthy, a to na
# kterémkoli uzlu. Předchozí úlohy nezůstávají, protože prod_deploy.sh -x předem odebere stack.
wait_for_candidate_health() {
    local deadline=$((SECONDS + health_timeout)) remaining limit delay tasks image state
    # Zbývající čas musí zůstat kladný: "timeout 0s" by limit příkazu vypnul.
    while remaining=$((deadline - SECONDS)); [ "${remaining}" -gt 0 ]; do
        limit=${docker_command_timeout}
        [ "${limit}" -le "${remaining}" ] || limit=${remaining}
        tasks=$(docker_timed "${limit}" service ps --no-trunc --filter desired-state=running \
            --format '{{.Image}} {{.CurrentState}}' "${web_service}" 2>>"${poll_errors}") || tasks=""
        while read -r image state _; do
            if [ "${state}" = "Running" ] && image_matches "${image}"; then
                return 0
            fi
        done <<< "${tasks}"
        remaining=$((deadline - SECONDS))
        if [ "${remaining}" -gt 0 ]; then
            delay=${health_interval}
            [ "${delay}" -le "${remaining}" ] || delay=${remaining}
            sleep "${delay}"
        fi
    done
    return 1
}

# Po neúspěšném čekání vypíše poslední chyby Dockeru a všechny úlohy včetně ukončených.
print_candidate_state() {
    echo "Last Docker errors during the health check:"
    tail -n 5 -- "${poll_errors}"
    echo "Tasks of ${web_service} (name, node, state, error):"
    docker_timed "${docker_command_timeout}" service ps --no-trunc \
        --format '{{.Name}} {{.Node}} {{.CurrentState}} {{.Error}}' "${web_service}" ||
        echo "docker service ps failed with exit status $?"
}

stack_name="swarm_webamcr"
web_service="${stack_name}_web"
raw_deployment_tag=${1:?Missing deployment tag}
current_deployment_tag="${raw_deployment_tag#v}"
git_deployment_tag="v${current_deployment_tag}"
deployment_root=${2:?Missing deployment root}
image_source=$(printf '%s' "${3:?Missing image source}" | tr '[:upper:]' '[:lower:]')

health_interval=${WEB_HEALTH_INTERVAL_SECONDS:-5}
health_timeout=${WEB_HEALTH_TIMEOUT_SECONDS:-900}
docker_command_timeout=10
if ! [[ "${health_interval}" =~ ^[0-9]+$ && "${health_timeout}" =~ ^[1-9][0-9]*$ ]]; then
    echo "Invalid web health-check interval or timeout" >&2
    exit 1
fi
command -v timeout >/dev/null 2>&1 || { echo "Missing timeout command" >&2; exit 1; }

d_stamp="$(date +%Y%m%dT%H%M%S)"
logpath="${deployment_root}/logs"
scriptpath="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
logfile="deployment_${d_stamp}.log"
logfilepath="${logpath}/${logfile}"
path_last_tag="${logpath}/last_deployment_tag.txt"

mkdir -p "${logpath}" || exit 1
controller_dir=$(mktemp -d) || exit 1
trap 'rm -rf -- "${controller_dir}"' EXIT
poll_errors="${controller_dir}/health_check_errors.log"
: > "${poll_errors}" || exit 1
# Kopie chrání ruční spuštění z repozitáře serveru: git checkout níže by jinak před
# nasazením vyměnil prod_deploy.sh za verzi ze zvoleného tagu.
cp -- "${scriptpath}/deployment_images.sh" "${scriptpath}/prod_deploy.sh" "${controller_dir}/" || exit 1
source "${controller_dir}/deployment_images.sh" || exit 1
set_deployment_images "${image_source}" "${current_deployment_tag}" || exit 1
expected_image="${amcr_image}"

# Repo update. A failed prerequisite must not be recorded as a successful release.
git stash push -m "CI_autostash_${current_deployment_tag}_${d_stamp}" || exit 1
git fetch --all --tags --force --prune --prune-tags || exit 1
git checkout -f "refs/tags/${git_deployment_tag}" || exit 1

print_d1 "START DEPLOYMENT SCRIPT @${d_stamp}"
print_d1 "DOCKER ROLLING OUT FROM ${image_source} - TAG ${current_deployment_tag}"
bash "${controller_dir}/prod_deploy.sh" -x || exit 1
bash "${controller_dir}/prod_deploy.sh" "${image_source}" -t "${current_deployment_tag}" || exit 1

print_d1 "WAITING FOR CANDIDATE WEB HEALTH"
if ! wait_for_candidate_health; then
    print_d1 "CHECK NOK - candidate health unavailable or timed out; previous tag retained"
    print_candidate_state 2>&1 | tee -a "${logfilepath}"
    exit 1
fi
print_d1 "CHECK OK"

tag_tmp=$(mktemp "${path_last_tag}.XXXXXX") || exit 1
if [ -e "${path_last_tag}" ]; then
    cp -p -- "${path_last_tag}" "${tag_tmp}" || { rm -f -- "${tag_tmp}"; exit 1; }
else
    chmod 644 "${tag_tmp}" || { rm -f -- "${tag_tmp}"; exit 1; }
fi
if ! printf '%s\n' "${current_deployment_tag}" > "${tag_tmp}"; then
    rm -f -- "${tag_tmp}"
    exit 1
fi
if ! mv -f -- "${tag_tmp}" "${path_last_tag}"; then
    rm -f -- "${tag_tmp}"
    exit 1
fi
print_d1 "RECORDED TAG ${current_deployment_tag}"
