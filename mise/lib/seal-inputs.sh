# shellcheck shell=bash
# Shared resolution of the sealed image's inputs (#1582): resolve_seal_epoch,
# seal_timestamp and seal_inputs, used by mise/tasks/seal-uki and
# scripts/ensure-sealed-image.sh so the two can't disagree.
#
# Not a mise task: `mise` only scans `mise/tasks/`, so this file can be sourced
# without becoming a runnable task. Callers source it with:
#
#     source "$(dirname "${BASH_SOURCE[0]}")/../lib/seal-inputs.sh"
#
# resolve_seal_epoch SETS the shell variable SEAL_EPOCH in the caller (it does
# NOT export it: callers pass it on explicitly, e.g. `--build-arg`); it prints
# nothing on success. Call it directly, since a subshell would lose the
# assignment, or as `epoch=$(resolve_seal_epoch && echo "$SEAL_EPOCH")` when the
# value must stay out of the caller's shell (scripts/ensure-sealed-image.sh). On
# failure it prints the error to stderr and exits the calling shell (or that
# subshell) with status 1 (it is meant for `set -e` tasks).
#
# SEAL_EPOCH is the UTC epoch the `.auth` files' EFI_TIME is pinned to:
#   - unset: max(committer time of HEAD, files/secure-boot/efi-time-floor).
#     If the commit time or the floor can't be read it stays empty and fails
#     validation (an unreadable floor must not silently weaken the ordering).
#   - set (even to the empty string): used as given, then validated, so an
#     explicit `SEAL_EPOCH=` fails and never falls back to the commit time.
#   - set while GITHUB_ACTIONS=true: refused, CI always derives it. A value this
#     function derived itself is remembered in the non-exported variable
#     _SEAL_EPOCH_DERIVED, so calling it again in the same shell is fine. Because
#     neither variable is exported, a child process starts clean and derives
#     again, while a SEAL_EPOCH inherited from the environment (a real override)
#     is still refused.
#
# The floor and the ordering argument are in docs/skills/secure-boot.md.
# Paths are relative to the repository root, like the rest of the seal tasks.

# An exported marker came from the environment, not from this function: drop it,
# so a caller can't pre-set the marker to slip a SEAL_EPOCH override past CI.
if [[ "$(declare -p _SEAL_EPOCH_DERIVED 2>/dev/null)" == "declare -"*x* ]]; then
    unset _SEAL_EPOCH_DERIVED
fi

resolve_seal_epoch() {
    if [ -n "${SEAL_EPOCH+set}" ] && [ "${GITHUB_ACTIONS:-}" = "true" ] \
        && { [ "${_SEAL_EPOCH_DERIVED+set}" != "set" ] || [ "${SEAL_EPOCH}" != "${_SEAL_EPOCH_DERIVED}" ]; }; then
        echo "==> ERROR: SEAL_EPOCH can't be overridden in CI (#1582)" >&2
        exit 1
    fi
    if [ -z "${SEAL_EPOCH+set}" ]; then
        local commit_time floor
        commit_time=$(git log -1 --format=%ct 2>/dev/null || true)
        floor=$(tr -d '[:space:]' < files/secure-boot/efi-time-floor 2>/dev/null || true)
        SEAL_EPOCH=""
        _SEAL_EPOCH_DERIVED=""
        if [[ "${commit_time}" =~ ^[1-9][0-9]*$ && "${floor}" =~ ^[1-9][0-9]*$ ]]; then
            SEAL_EPOCH="${commit_time}"
            if [ "${floor}" -gt "${commit_time}" ]; then
                SEAL_EPOCH="${floor}"
            fi
            _SEAL_EPOCH_DERIVED="${SEAL_EPOCH}"
        fi
    fi
    if [[ ! "${SEAL_EPOCH}" =~ ^[1-9][0-9]*$ ]]; then
        echo "==> ERROR: no valid commit time for the .auth EFI_TIME (#1582); run from a git checkout or set SEAL_EPOCH=<seconds>" >&2
        exit 1
    fi
}

# seal_timestamp <image> prints the `podman build --timestamp` value for a seal
# of <image>: the epoch held in its /usr/lib/clock-epoch. On failure it prints
# the error to stderr and returns 1 (call it in `$(...)` from a `set -e` task).
#
# Why this value and not BuildStream's 1321009871 (#1582): `--timestamp` rewrites
# every mtime in the squashed layer, and systemd resets the clock to the newest of
# its built-in epoch and /usr/lib/clock-epoch's mtime (#1595). The Containerfile's
# sealed stage sets that mtime to the file's content, so rewriting every mtime to the
# same value keeps it, while 1321009871 would bring #1595 back on every sealed
# image. The value is fixed for a given input image, so the seal stays reproducible.
seal_timestamp() {
    local ts
    if ! ts=$(podman run --rm --network none --entrypoint cat "$1" /usr/lib/clock-epoch); then
        echo "==> ERROR: can't read /usr/lib/clock-epoch from $1 for the seal timestamp (#1582, #1595)" >&2
        return 1
    fi
    if [[ ! "${ts}" =~ ^[1-9][0-9]*$ ]]; then
        echo "==> ERROR: /usr/lib/clock-epoch in $1 holds '${ts}', want epoch seconds (#1582, #1595)" >&2
        return 1
    fi
    printf '%s\n' "${ts}"
}

# seal_inputs <source-id> <seal-epoch> <timestamp> prints the hex sha256 that
# `seal-uki` puts in the org.starlit-os.krytis.seal-inputs label of :sealed-base
# and :sealed, and that scripts/ensure-sealed-image.sh compares to decide whether
# :sealed is fresh. It hashes a canonical list of everything that changes the
# seal's output: the input image ID, SEAL_EPOCH, the --timestamp value, and the
# sha256 of each file below. Only the public certificates stand for the keys; the
# private keys are never hashed. A missing file is listed as missing, so a check
# made before `pull-keys` simply doesn't match. Change the list and its `format`
# line together: every existing label then mismatches once and re-seals.
# On bad arguments it prints the error to stderr and returns 1.
seal_inputs() {
    local source_id="${1:-}" epoch="${2:-}" ts="${3:-}" f
    source_id=${source_id#sha256:}
    if [[ ! "${source_id}" =~ ^[0-9a-f]{64}$ || ! "${epoch}" =~ ^[1-9][0-9]*$ || ! "${ts}" =~ ^[1-9][0-9]*$ ]]; then
        echo "==> ERROR: seal_inputs <image-id> <seal-epoch> <timestamp>, got '${source_id}' '${epoch}' '${ts}'" >&2
        return 1
    fi
    {
        printf 'format 2\n'
        printf 'source-id %s\n' "${source_id}"
        printf 'seal-epoch %s\n' "${epoch}"
        printf 'timestamp %s\n' "${ts}"
        {
            printf '%s\n' files/boot-keys/PK.crt files/boot-keys/KEK.crt files/boot-keys/db.crt \
                Containerfile Containerfile.seal-uki mise/tasks/seal-uki \
                mise/lib/pcr-key.sh files/secure-boot/tpm2-pcr-public.pem files/secure-boot/owner-guid files/secure-boot/efi-time-floor
            printf '%s\n' files/microsoft-uefi-certs/* | LC_ALL=C sort
        } | while IFS= read -r f; do
            if [ -f "${f}" ]; then
                printf 'file %s %s\n' "$(sha256sum < "${f}" | cut -d' ' -f1)" "${f}"
            else
                printf 'file missing %s\n' "${f}"
            fi
        done
    } | sha256sum | cut -d' ' -f1
}
