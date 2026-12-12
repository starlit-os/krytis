# shellcheck shell=bash
# Shared resolution of the sealed image's inputs (#1582).
#
# Not a mise task: `mise` only scans `mise/tasks/`, so this file can be sourced
# without becoming a runnable task. Callers source it with:
#
#     source "$(dirname "${BASH_SOURCE[0]}")/../lib/seal-inputs.sh"
#
# resolve_seal_epoch SETS the shell variable SEAL_EPOCH (and exports it) in the
# caller; it prints nothing on success. Call it directly, not in `$(...)`, since
# a subshell would lose the assignment. On failure it prints the error to stderr
# and exits the calling shell with status 1 (it is meant for `set -e` tasks).
#
# SEAL_EPOCH is the UTC epoch the `.auth` files' EFI_TIME is pinned to:
#   - unset: max(committer time of HEAD, files/secure-boot/efi-time-floor).
#     If the commit time or the floor can't be read it stays empty and fails
#     validation (an unreadable floor must not silently weaken the ordering).
#   - set (even to the empty string): used as given, then validated, so an
#     explicit `SEAL_EPOCH=` fails and never falls back to the commit time.
#   - set while GITHUB_ACTIONS=true: refused, CI always derives it.
#
# The floor and the ordering argument are in docs/skills/secure-boot.md.
# Paths are relative to the repository root, like the rest of the seal tasks.

resolve_seal_epoch() {
    if [ -n "${SEAL_EPOCH+set}" ] && [ "${GITHUB_ACTIONS:-}" = "true" ]; then
        echo "==> ERROR: SEAL_EPOCH can't be overridden in CI (#1582)" >&2
        exit 1
    fi
    if [ -z "${SEAL_EPOCH+set}" ]; then
        local commit_time floor
        commit_time=$(git log -1 --format=%ct 2>/dev/null || true)
        floor=$(tr -d '[:space:]' < files/secure-boot/efi-time-floor 2>/dev/null || true)
        SEAL_EPOCH=""
        if [[ "${commit_time}" =~ ^[1-9][0-9]*$ && "${floor}" =~ ^[1-9][0-9]*$ ]]; then
            SEAL_EPOCH="${commit_time}"
            if [ "${floor}" -gt "${commit_time}" ]; then
                SEAL_EPOCH="${floor}"
            fi
        fi
    fi
    if [[ ! "${SEAL_EPOCH}" =~ ^[1-9][0-9]*$ ]]; then
        echo "==> ERROR: no valid commit time for the .auth EFI_TIME (#1582); run from a git checkout or set SEAL_EPOCH=<seconds>" >&2
        exit 1
    fi
    export SEAL_EPOCH
}
