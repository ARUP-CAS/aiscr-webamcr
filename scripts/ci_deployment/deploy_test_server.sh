#!/bin/bash

print_d1 () {
    echo "----------------"
    echo "${1}" | tee -a ${logfilepath}
    echo "----------------"

}
print_d1 "Start script deploy_test_server.sh"
stack_name="swarm_webamcr"

current_deployment_tag="test"
deployment_root="${1}"
ref="${2}"
ref_type="${3}"

if [ -z "${deployment_root}" ]; then
    echo "Error: 'deployment_root' parameter is required." >&2
    exit 1
fi

if [ -z "${ref}" ]; then
    echo "Error: 'ref' parameter is required." >&2
    exit 1
fi

echo "${deployment_root}"
echo "${ref}"
echo "${ref_type}"

d_stamp="$(date +%Y%m%dT%H%M%S)"
logpath="${deployment_root}/logs"
scriptpath="${deployment_root}/scripts"
logfile="deployment_${d_stamp}.log"
logfilepath="${logpath}/${logfile}"
path_last_tag="${logpath}/last_test_deployment_tag.txt"

find "$logpath" -name "$logfile" -type f -mtime +5 -exec rm -f {} \;

mkdir -p ${logpath}

print_d1 "Update repository..."


git fetch origin --prune --prune-tags --tags --force
git clean -fd
git restore .

# Pokud typ reference není předán, automaticky ho zjisti (tag vs. branch)
if [ -z "${ref_type}" ]; then
    if git show-ref --verify --quiet "refs/tags/${ref}"; then
        ref_type="tag"
    else
        ref_type="branch"
    fi
fi

if [ "${ref_type}" = "tag" ]; then
    print_d1 "Deploying TAG ${ref}"
    git checkout --force "refs/tags/${ref}" || exit 1
    git reset --hard "refs/tags/${ref}" || exit 1
else
    print_d1 "Deploying BRANCH ${ref}"
    git checkout -B "${ref}" "origin/${ref}" || exit 1
    git reset --hard "origin/${ref}" || exit 1
fi


#Prints
print_d1 "START DEPLOYMENT SCRIPT @${d_stamp}"

#Docker deployement
chmod +x ${scriptpath}/test_deploy.sh
${scriptpath}/test_deploy.sh -x || exit 1
${scriptpath}/test_deploy.sh -q || exit 1

#Status check
print_d1 "STATUS CHECK"
timeout=600         # max čas čekání v sekundách (10 minut)
interval=20          # čas mezi kontrolami
elapsed=0
while true; do
    # Získat seznam kontejnerů se stavem "health: starting"
    unhealthy=$(sudo docker ps --filter "health=starting" --format '{{.ID}}')
    # Služby stacku, které ještě nemají spuštěné všechny repliky (např. se stahuje image
    # a kontejner zatím neexistuje, takže ho filtr health=starting nevidí). Filtr podle štítku
    # stacku je přesný (name= je substring). Služby škálované na 0 mají 0/0, dokončené
    # jednorázové joby ("0/1 (1/1 completed)") se přeskakují.
    not_running=$(sudo docker service ls --filter "label=com.docker.stack.namespace=${stack_name}" \
        --format '{{.Name}} {{.Replicas}}' \
        | awk '!/completed/ {split($2, r, "/"); if (r[1] != r[2]) print $1 " (" $2 ")"}')

    if [ -z "$unhealthy" ] && [ -z "$not_running" ]; then
        print_d1 "ALL CONTAINERS ARE HEALTHY"
        break
    fi

    if [ "$elapsed" -ge "$timeout" ]; then
        print_d1 "TIMEOUT Some containers are still not healthy!"
        docker ps --filter "health=starting"
        echo "${not_running}"
        exit 1
    fi

    print_d1 "Waiting... still unhealthy containers:"
    docker ps --filter "health=starting" --format '→ {{.Names}} ({{.Status}})'
    if [ -n "$not_running" ]; then
        echo "${not_running}" | sed 's/^/→ not running: /'
    fi

    sleep "$interval"
    elapsed=$((elapsed + interval))
done

#IN CASE of ERROR reverts
#TBD

#FINAL
print_d1 "Cloning test database"
# "script" bez -e vrací 0 i po selhání příkazu, který spouští.
docker exec -i $(docker ps -q -f name=swarm_webamcr_web) script -q -e -c "python3 /scripts/db/clone_test_db.py" || {
    print_d1 "ERROR: cloning the test database failed"
    exit 1
}

# Kompakce paměti před testy. Build image a start stacku rozdrobí volnou paměť; bez souvislých
# bloků pak kswapd při testech vyhazuje page cache i při několika GB volné RAM a testy se
# zpomalí (Run tests #169: +11 min). Page cache zůstává, jen se přeskládají stránky.
# /proc/buddyinfo = počet volných bloků podle řádu 0-10 (4 kB až 4 MB) v zóně Normal.
print_d1 "Memory compaction"
grep Normal /proc/buddyinfo || true
# Přes sudo jako volání dockeru výše - zápis do /proc/sys vyžaduje root.
if echo 1 | sudo tee /proc/sys/vm/compact_memory > /dev/null; then
    grep Normal /proc/buddyinfo || true
else
    echo "WARNING: memory compaction failed"
fi

print_d1 "PUTTING TAG ${current_deployment_tag} as LAST into ${path_last_tag}"
echo "${current_deployment_tag}" > ${path_last_tag}

print_d1 "EXITING"
