#!/usr/bin/bash
# scripts/iso-assert-secure-boot-install.sh <disk>
# Runs as root INSIDE the live VM, right after fisherman installed to <disk>
# through krytis-fisherman (#1822, part 3). scripts/iso-install-fisherman.sh
# uploads and runs it. Exits non-zero, with a FAIL line per broken assertion.
#
# Sealed target (its ESP's UKIs verify against the Krytis db certificate):
#   - EFI/BOOT/BOOTX64.EFI and EFI/krytis/a/shimx64.efi are the image's shim;
#   - both grubx64.efi (systemd-boot) verify against krytis-db.cer;
#   - the "StarlitOS Krytis" entry is first in BootOrder and is BootNext, and no
#     \EFI\systemd\ entry names this ESP;
#   - MokNew holds the Krytis certificate, unless the firmware already trusts it.
# Unsealed target: BOOTX64.EFI is not shim, NVRAM has no Krytis entry, MokNew is
# empty.

# check() evals its condition strings, which read the variables set below.
# shellcheck disable=SC2034
set -uo pipefail

DISK=$1
DATA=/usr/lib/krytis/secure-boot
ESP_TYPE=c12a7328-f81f-11d2-ba4b-00a0c93ec93b
FAILED=0
pass() { echo "    PASS: $1"; }
fail() { echo "    FAIL: $1"; FAILED=1; }
check() { if eval "$2"; then pass "$1"; else fail "$1"; fi; }

read -r ESP PARTUUID < <(lsblk -lnpo NAME,PARTTYPE,PARTUUID "$DISK" | awk -v t="$ESP_TYPE" 'tolower($2)==t {print $1, $3}')
[ -n "${ESP:-}" ] || { echo "    FAIL: no ESP on $DISK"; exit 1; }
MNT=$(mktemp -d)
mount -o ro "$ESP" "$MNT" || { echo "    FAIL: can't mount $ESP"; exit 1; }
trap 'umount "$MNT"; rmdir "$MNT"' EXIT

STATUS=$(krytis-secure-boot status --json --esp "$MNT")
field() { printf '%s' "$STATUS" | python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
SEALED=$(field sealed)
TRUST=$(field trust)
# mokutil --list-new prints nothing at all when MokNew doesn't exist (no "MokNew
# is empty"), so an empty queue is judged by part 2's mok_pending instead.
PENDING=$(field mok_pending)
BOOTMGR=$(efibootmgr -v)
KRYTIS_ENTRY=$(printf '%s\n' "$BOOTMGR" | sed -nE 's/^Boot([0-9A-Fa-f]{4})\*? StarlitOS Krytis\t.*/\1/p' | head -1)
NEW=$(mokutil --list-new 2>&1 || true)
echo "==> Secure Boot install checks on $DISK (ESP $ESP, sealed=$SEALED, trust=$TRUST)"

if [ "$SEALED" = yes ]; then
    check "EFI/BOOT/BOOTX64.EFI is shim" 'cmp -s "$MNT/EFI/BOOT/BOOTX64.EFI" "$DATA/shimx64.efi"'
    check "EFI/krytis/a/shimx64.efi is shim" 'cmp -s "$MNT/EFI/krytis/a/shimx64.efi" "$DATA/shimx64.efi"'
    PEM=$(mktemp)
    openssl x509 -inform DER -in "$DATA/krytis-db.cer" -out "$PEM"
    for loader in EFI/BOOT/grubx64.efi EFI/krytis/a/grubx64.efi; do
        check "$loader verifies against krytis-db.cer" 'sbverify --cert "$PEM" "$MNT/$loader" >/dev/null 2>&1'
    done
    rm -f "$PEM"
    check "a StarlitOS Krytis entry exists" '[ -n "$KRYTIS_ENTRY" ]'
    check "it is first in BootOrder" 'printf "%s\n" "$BOOTMGR" | grep -qE "^BootOrder: ${KRYTIS_ENTRY:-none}(,|$)"'
    check "BootNext is it" 'printf "%s\n" "$BOOTMGR" | grep -qx "BootNext: ${KRYTIS_ENTRY:-none}"'
    check "no \\EFI\\systemd\\ entry names this ESP" \
        '! printf "%s\n" "$BOOTMGR" | grep -i "$PARTUUID" | grep -qi "\\\\EFI\\\\systemd\\\\"'
    if [ "$TRUST" = none ]; then
        FPR=$(openssl x509 -inform DER -in "$DATA/krytis-db.cer" -noout -fingerprint -sha1 | sed 's/.*=//' | tr 'A-F' 'a-f')
        check "MokNew holds the Krytis certificate" 'printf "%s\n" "$NEW" | tr "A-F" "a-f" | grep -qF "$FPR"'
    else
        check "trusted already (trust=$TRUST): nothing queued" '[ "$PENDING" = no ]'
    fi
else
    check "BOOTX64.EFI is not shim" '! cmp -s "$MNT/EFI/BOOT/BOOTX64.EFI" "$DATA/shimx64.efi"'
    check "no StarlitOS Krytis entry" '[ -z "$KRYTIS_ENTRY" ]'
    check "nothing queued" '[ "$PENDING" = no ]'
fi

if [ "$FAILED" = 0 ]; then
    echo "==> Secure Boot install checks PASSED"
else
    echo "==> Secure Boot install checks FAILED. mokutil --list-new said:"
    printf '%s\n' "$NEW" | sed 's/^/      /'
    echo "    krytis-secure-boot status:"
    krytis-secure-boot status --esp "$MNT" 2>&1 | sed 's/^/      /'
fi
exit "$FAILED"
