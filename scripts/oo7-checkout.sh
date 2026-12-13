#!/usr/bin/env bash
# Tests consume different subsets of the same installed tree. Check out each
# artifact alone so the test cannot accidentally run a binary from the host.
set -euo pipefail
dest=$1
shift
mkdir -p "$dest"
for part in "$@"; do
    case "$part" in
        login-helper) element=config/oo7-login-helper.bst ;;
        daemon|portal|pam) element="gnome-build-meta.bst:core-deps/oo7-$part.bst" ;;
        *) echo "Unknown oo7 component: $part" >&2; exit 1 ;;
    esac
    mise run bst artifact checkout --deps none --no-integrate "$element" --directory "$dest.$part"
    cp -a "$dest.$part/." "$dest/"
done
