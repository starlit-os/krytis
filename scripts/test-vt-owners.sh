#!/usr/bin/env bash
# Exercise the real VT assertions and both access paths without Podman.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export FIXTURE="$tmp/tree" TRACE="$tmp/calls" PATH="$tmp:$PATH"
units=$FIXTURE/usr/lib/systemd/system
mkdir -p "$units"/{getty.target.wants,plymouth-quit.service.d,greetd.service.d} \
    "$FIXTURE"/usr/{lib/systemd/logind.conf.d,libexec/krytis,bin}
for vt in 2 3 4; do
    ln -s ../kmsconvt@.service "$units/getty.target.wants/kmsconvt@tty$vt.service"
done
echo NAutoVTs=4 >"$FIXTURE/usr/lib/systemd/logind.conf.d/layout.conf"
printf '%s\n' ExecStart= 'ExecStart=plymouth quit --retain-splash' >"$units/plymouth-quit.service.d/10-retain-splash.conf"
echo OnFailure=krytis-greeter-fallback.service >"$units/greetd.service.d/10-splash-fallback.conf"
echo ExecStart=/usr/libexec/krytis/greeter-fallback.sh >"$units/krytis-greeter-fallback.service"
echo 'is-active || chvt' >"$FIXTURE/usr/libexec/krytis/greeter-fallback.sh"
touch "$FIXTURE/usr/bin/chvt"
chmod +x "$FIXTURE/usr/bin/chvt" "$FIXTURE/usr/libexec/krytis/greeter-fallback.sh"

cat >"$tmp/findmnt" <<'STUB'
#!/usr/bin/env bash
echo "${OPTIONS:-ro,relatime}"
STUB
cat >"$tmp/podman" <<'STUB'
#!/usr/bin/env bash
echo "$*" >>"$TRACE"
case "$1 $2" in
    "image inspect") echo fixed-id ;;
    "unshare bash") shift; exec "$@" ;;
    "image mount") echo "$FIXTURE" ;;
    "image unmount") exit "${UNMOUNT_STATUS:-0}" ;;
    "create "*) echo fixture-ctr ;;
    "export fixture-ctr") tar -C "$FIXTURE" -cf - . && exit "${EXPORT_STATUS:-0}" ;;
    "rm fixture-ctr") exit 0 ;;
    *) exit 99 ;;
esac
STUB
chmod +x "$tmp/podman" "$tmp/findmnt"
check() {
    local rc=0
    : >"$TRACE"
    ./mise/tasks/vt-owners-test >"$tmp/out" 2>&1 || rc=$?
    if [[ $rc != "$1" ]]; then
        cat "$TRACE" "$tmp/out" >&2
        exit 1
    fi
}
usage_tree="$FIXTURE" check 0
test ! -s "$TRACE"
check 0
grep -qx 'image unmount fixed-id' "$TRACE"
OPTIONS=rw check 0
grep -qx 'create fixed-id /bin/true' "$TRACE"
grep -qx 'rm fixture-ctr' "$TRACE"
OPTIONS=rw EXPORT_STATUS=1 check 1
grep -q 'FAILED to extract' "$tmp/out"
grep -qx 'rm fixture-ctr' "$TRACE"
usage_keep=true check 0
kept=$(sed -n 's/^==> scratch kept at //p' "$tmp/out")
[[ $kept == /var/tmp/vt-owners-test.?????? && -x "$kept/rootfs/usr/bin/chvt" ]]
rm -rf -- "$kept"
UNMOUNT_STATUS=1 check 1
ln -s kmscon.service "$units/autovt@.service"
for opts in ro rw; do
    OPTIONS=$opts check 1
    grep -q 'FAIL  autovt@.service' "$tmp/out"
    if [[ $opts == ro ]]; then
        grep -qx 'image unmount fixed-id' "$TRACE"
        if grep -q '^create ' "$TRACE"; then exit 1; fi
    fi
done
echo 'VT access and assertion fixtures passed'
