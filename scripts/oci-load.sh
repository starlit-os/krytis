#!/usr/bin/env bash
# Load an oci/krytis/image.bst artifact tar into podman local storage (#2078).
#
#   oci-load.sh state <key>                  print the state line for <key>
#   oci-load.sh fresh <tag> <state-file> <key>
#                                            exit 0 if <tag> already holds what
#                                            <key> and the assembler produce
#   oci-load.sh load <tag> <state-file> <key> -- <command...>
#                                            assemble what <command> writes
#                                            (an artifact tar) and load it
#
# The state line is "<image.bst key> <sha256 of scripts/oci-assemble.py>
# <image ID> <sha256 of include/image-version.yml>": the BuildStream key covers
# neither how the layer is assembled nor the version stamped into it (#2065), so
# a change to either alone must force a reload.
#
# `load` is atomic: the image is pulled under a temporary tag, and <tag> and
# the state file only change after every step has succeeded, including
# <command> itself. A tar cut short between members reads as a clean end of
# archive, so the producer's exit status is the only sign of a failed
# checkout; running it here lets pipefail catch it before anything is
# promoted. A failure leaves the previous <tag>, the previous state and no
# temporary tag or layout behind. Loads into one tag are serialized on a
# per-tag lock in $XDG_RUNTIME_DIR.
# OCI_ASSEMBLE and OCI_STAMP_FILE override the assembler and stamp paths
# (oci-assemble-test uses them).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ASSEMBLE="${OCI_ASSEMBLE:-${HERE}/oci-assemble.py}"
STAMP_FILE="${OCI_STAMP_FILE:-${HERE}/../include/image-version.yml}"
# Free space the layout needs: the uncompressed layer (6.8 GB as of
# 2026-12-12) plus headroom. load-image-test lowers it for its fixtures.
NEED_KB="${OCI_LOAD_NEED_KB:-$((9 * 1024 * 1024))}"

assembler_hash() { sha256sum "$ASSEMBLE" | cut -d' ' -f1; }

cmd="${1:-}"
case "$cmd" in
state)
    echo "$2 $(assembler_hash)"
    ;;
fresh)
    tag=$2 state_file=$3 key=$4
    [ -f "$state_file" ] || exit 1
    read -r prev_key prev_hash prev_id prev_stamp < "$state_file" || exit 1
    [ -f "$STAMP_FILE" ] && [ "$prev_stamp" = "$(sha256sum < "$STAMP_FILE" | cut -d' ' -f1)" ] || exit 1
    [ "$prev_key" = "$key" ] && [ "$prev_hash" = "$(assembler_hash)" ] || exit 1
    cur_id=$(podman image inspect "$tag" --format '{{.Id}}' 2>/dev/null) || exit 1
    [ "$cur_id" = "$prev_id" ]
    ;;
load)
    tag=$2 state_file=$3 key=$4
    shift 4
    if [ "${1:-}" != "--" ] || [ $# -lt 2 ]; then
        echo "usage: $0 load <tag> <state-file> <key> -- <command...>" >&2
        exit 2
    fi
    shift
    # One lock per target tag, shared by every worktree that loads into it,
    # so two loads can't interleave their promotion and rollback.
    lock_dir="${XDG_RUNTIME_DIR:-$(dirname "$state_file")}"
    exec 9>"${lock_dir}/krytis-oci-load.$(printf '%s' "$tag" | tr -c 'A-Za-z0-9._-' '_').lock"
    flock 9
    # Put the layout wherever there is most room: /var/tmp, or the runtime dir.
    tmpbase=/var/tmp
    for candidate in "${XDG_RUNTIME_DIR:-}" "${TMPDIR:-}"; do
        [ -n "$candidate" ] && [ -d "$candidate" ] || continue
        if [ "$(df --output=avail "$candidate" | tail -1)" -gt "$(df --output=avail "$tmpbase" | tail -1)" ]; then
            tmpbase=$candidate
        fi
    done
    avail=$(df --output=avail "$tmpbase" | tail -1)
    if [ "$avail" -lt "$NEED_KB" ]; then
        echo "==> ERROR: ${tmpbase} has $((avail / 1024)) MiB free; assembling the image needs $((NEED_KB / 1024)) MiB" >&2
        exit 1
    fi
    # mktemp's 0700 directory is the layout itself: the assembler fills it in
    # place, so no other user can swap it out between creation and the pull.
    layout=$(mktemp -d -p "$tmpbase" krytis-oci-load.XXXXXX)
    tmp_tag="${tag%:*}:load-$$"
    state_tmp=""
    # Use and hash private copies, so an edit to the assembler or the stamp
    # mid-load can't record a hash for something that didn't produce this image.
    assembler=$(mktemp -p "$tmpbase" krytis-oci-assemble.XXXXXX)
    stamp=$(mktemp -p "$tmpbase" krytis-oci-assemble.XXXXXX)
    cleanup() {
        rm -rf -- "$layout"
        rm -f -- "$assembler" "$stamp"
        [ -z "$state_tmp" ] || rm -f -- "$state_tmp"
        podman untag "$tmp_tag" "$tmp_tag" >/dev/null 2>&1 || true
    }
    trap cleanup EXIT
    cat -- "$ASSEMBLE" > "$assembler"
    cat -- "$STAMP_FILE" > "$stamp"
    stamp_sha=$(sha256sum < "$stamp" | cut -d' ' -f1)
    assembler_sha=$(sha256sum "$assembler" | cut -d' ' -f1)
    "$@" | python3 -I "$assembler" "$layout" "$stamp"
    id=$(podman pull -q "oci:${layout}")
    podman tag "$id" "$tmp_tag"
    # Write the new state before promoting, so a state dir that can't be
    # written fails while <tag> still holds the previous image.
    state_tmp=$(mktemp "${state_file}.XXXXXX")
    echo "$key $assembler_sha $id $stamp_sha" > "$state_tmp"
    prev_id=$(podman image inspect "$tag" --format '{{.Id}}' 2>/dev/null || true)
    podman tag "$id" "$tag"
    if ! mv -f "$state_tmp" "$state_file"; then
        # Put <tag> back so it and the state file still agree, unless
        # something outside the lock has moved it since.
        if [ "$(podman image inspect "$tag" --format '{{.Id}}' 2>/dev/null || true)" = "$id" ]; then
            if [ -n "$prev_id" ]; then podman tag "$prev_id" "$tag"; else podman untag "$id" "$tag" || true; fi
        fi
        echo "==> ERROR: could not write ${state_file}; ${tag} left as it was" >&2
        exit 1
    fi
    state_tmp=""
    echo "==> Loaded ${tag} (${id:0:12})"
    ;;
*)
    echo "usage: $0 state|fresh|load ..." >&2
    exit 2
    ;;
esac
