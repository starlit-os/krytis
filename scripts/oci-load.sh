#!/usr/bin/env bash
# Load an oci/krytis/image.bst artifact tar into podman local storage (#2078).
#
#   oci-load.sh state <key>                  print the state line for <key>
#   oci-load.sh fresh <tag> <state-file> <key>
#                                            exit 0 if <tag> already holds what
#                                            <key> and the assembler produce
#   oci-load.sh load <tag> <state-file> <key> < artifact.tar
#
# The state line is "<image.bst key> <sha256 of scripts/oci-assemble.py>
# <image ID>": the BuildStream key no longer covers how the layer is assembled,
# so a change to the assembler alone must force a reload.
#
# `load` is atomic: the image is pulled under a temporary tag, and <tag> and
# the state file only change after every step has succeeded. A failure leaves
# the previous <tag>, the previous state and no temporary tag or layout behind.
# OCI_ASSEMBLE overrides the assembler path (load-image-test uses it).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ASSEMBLE="${OCI_ASSEMBLE:-${HERE}/oci-assemble.py}"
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
    read -r prev_key prev_hash prev_id < "$state_file" || exit 1
    [ "$prev_key" = "$key" ] && [ "$prev_hash" = "$(assembler_hash)" ] || exit 1
    cur_id=$(podman image inspect "$tag" --format '{{.Id}}' 2>/dev/null) || exit 1
    [ "$cur_id" = "$prev_id" ]
    ;;
load)
    tag=$2 state_file=$3 key=$4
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
    layout=$(mktemp -d -p "$tmpbase" krytis-oci-load.XXXXXX)
    tmp_tag="${tag%:*}:load-$$"
    cleanup() {
        rm -rf -- "$layout"
        podman untag "$tmp_tag" "$tmp_tag" >/dev/null 2>&1 || true
    }
    trap cleanup EXIT
    # The layout dir must not exist yet for the assembler.
    rmdir "$layout"
    python3 -I "$ASSEMBLE" "$layout"
    id=$(podman pull -q "oci:${layout}")
    podman tag "$id" "$tmp_tag"
    # Promote only now that the whole artifact assembled and loaded.
    podman tag "$id" "$tag"
    echo "$key $(assembler_hash) $id" > "${state_file}.tmp"
    mv -f "${state_file}.tmp" "$state_file"
    echo "==> Loaded ${tag} (${id:0:12})"
    ;;
*)
    echo "usage: $0 state|fresh|load ..." >&2
    exit 2
    ;;
esac
