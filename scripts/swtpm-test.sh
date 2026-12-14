# shellcheck shell=bash
# Shared by the host tests and the Fedora boot runner.
SWTPM_PID=""

stop_swtpm() {
    if [[ -n "${SWTPM_PID}" ]]; then
        kill "${SWTPM_PID}" 2>/dev/null || true
        wait "${SWTPM_PID}" 2>/dev/null || true
        SWTPM_PID=""
    fi
}

# One process per QEMU connection. Reap it before reusing the state lock.
start_local_swtpm() {
    local dir="$1" log="$1/swtpm-$2.log"
    stop_swtpm
    mkdir -p "${dir}/state" || return 1
    rm -f "${dir}/swtpm.sock" || return 1
    swtpm socket --tpm2 --tpmstate "dir=${dir}/state" \
        --ctrl "type=unixio,path=${dir}/swtpm.sock" --log "file=${log},level=1" &
    SWTPM_PID=$!
    for _ in {1..100}; do
        kill -0 "${SWTPM_PID}" 2>/dev/null || break
        [[ -S "${dir}/swtpm.sock" ]] && return 0
        sleep 0.1
    done
    echo "ERROR: swtpm did not start in ${dir}" >&2
    cat "${log}" >&2 2>/dev/null || true
    return 1
}
