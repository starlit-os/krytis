#!/usr/bin/env bash
# Usage: tracking-subdir-changed.sh <repo-url> <old-sha> <new-sha> <subdir>
#
# For a tracked element that ships only one directory of a monorepo, tell a
# ref bump that changes that directory from one that only moves the rest of the
# repo. desktop/noctalia-plugin-mx-control.bst installs community-plugins'
# mx-control/ only, while every commit to any plugin there (the catalog bot's
# included) moves the tracked ref.
#
# Fetches both commits' trees without blobs and compares the subdir's tree id.
# Prints "changed" or "unchanged" and exits 0 or 1. Exits 2 when the answer is
# unknown (fetch failed, a commit is gone); the caller treats that as changed,
# so a lookup failure never hides an update.
set -euo pipefail

if [ $# -ne 4 ]; then
  echo "usage: $0 <repo-url> <old-sha> <new-sha> <subdir>" >&2
  exit 2
fi
url=$1 old=$2 new=$3 subdir=${4%/}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git -C "$tmp" init -q
if ! git -C "$tmp" fetch -q --depth=1 --filter=blob:none "$url" "$old" "$new" 2>"$tmp/err"; then
  echo "fetch of $old and $new from $url failed:" >&2
  cat "$tmp/err" >&2
  exit 2
fi

# A subdir missing on one side reads as an empty id, so adding or removing
# the directory counts as a change.
old_tree=$(git -C "$tmp" rev-parse -q --verify "$old:$subdir" 2>/dev/null || true)
new_tree=$(git -C "$tmp" rev-parse -q --verify "$new:$subdir" 2>/dev/null || true)
if [ -z "$old_tree" ] && [ -z "$new_tree" ]; then
  echo "$subdir/ exists in neither $old nor $new" >&2
  exit 2
fi
if [ "$old_tree" = "$new_tree" ]; then
  echo unchanged
  exit 1
fi
echo changed
