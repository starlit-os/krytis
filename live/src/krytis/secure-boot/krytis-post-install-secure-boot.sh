# shellcheck shell=bash
# Sourced by krytis-fisherman (the live ISO's fisherman wrapper) and by
# krytis-install-secure-boot-retry. After a successful install, put part 2's
# shim chain on the target ESP, point the firmware at it, and queue the Krytis
# MOK unless the firmware already trusts the certificate (#1822, part 3).
#
# Nothing here may fail the install: the caller ignores the return value and
# keeps fisherman's exit status. A failure tells the user how to retry instead.
#
# Overridable for mise run fisherman-wrapper-test:
#   KRYTIS_INSTALL_TARGET  where the resolved install disk is recorded
#   KRYTIS_SB_RUNDIR       where the target ESP is mounted
#   KRYTIS_LIVE_USER       the live session's user, for notifications

KRYTIS_INSTALL_TARGET=${KRYTIS_INSTALL_TARGET:-/run/krytis-install-target}
KRYTIS_SB_RUNDIR=${KRYTIS_SB_RUNDIR:-/run}
KRYTIS_LIVE_USER=${KRYTIS_LIVE_USER:-liveuser}
ESP_PARTTYPE=c12a7328-f81f-11d2-ba4b-00a0c93ec93b

krytis_sb_failure_text() {
    printf '%s' "Secure Boot setup didn't finish. Don't restart yet: run \"sudo krytis-install-secure-boot-retry\" in a terminal. If it fails again, turn Secure Boot off in your firmware settings before restarting, and run \"sudo krytis-secure-boot update && sudo krytis-secure-boot enroll\" once booted."
}

# Show the message on stdout (the installer's log, or the retry's terminal) and
# as a persistent notification in the live session. The notification is best
# effort: there is no session when the SSH test harness installs.
krytis_sb_tell() {
    printf '==> %s\n' "$1"
    # The notification's title already says "Secure Boot".
    systemd-run --user -M "${KRYTIS_LIVE_USER}@" --wait --quiet --collect \
        notify-send --urgency=critical --app-name="StarlitOS Krytis" "Secure Boot" "${1#Secure Boot: }" \
        >/dev/null 2>&1 || true
}

krytis_sb_fail() {
    printf 'krytis-secure-boot: %s\n' "$1" >&2
    krytis_sb_tell "$(krytis_sb_failure_text)"
    return 1
}

# The disk's only direct ESP partition, as "<device> <partition number>".
krytis_sb_find_esp() {
    local disk=$1 name parttype partn found=()
    while read -r name parttype partn; do
        [ "${parttype,,}" = "$ESP_PARTTYPE" ] && found+=("$name $partn")
    done < <(lsblk -lnpo NAME,PARTTYPE,PARTN "$disk" 2>/dev/null)
    [ "${#found[@]}" -eq 1 ] || return 1
    printf '%s\n' "${found[0]}"
}

# $1: the install disk, already resolved with realpath before fisherman ran.
krytis_sb_post_install() {
    local disk=$1 esp part mnt status word rc=0
    printf '%s\n' "$disk" >"$KRYTIS_INSTALL_TARGET" 2>/dev/null || true

    read -r esp part < <(krytis_sb_find_esp "$disk") ||
        { krytis_sb_fail "expected exactly one ESP partition on $disk"; return 1; }

    mnt=$(mktemp -d "$KRYTIS_SB_RUNDIR/krytis-target-esp.XXXXXX") ||
        { krytis_sb_fail "can't create a mount point"; return 1; }
    if ! mount "$esp" "$mnt"; then
        rmdir "$mnt" 2>/dev/null
        krytis_sb_fail "can't mount $esp"
        return 1
    fi

    # An unsealed payload (build-iso without --sealed) has nothing for shim to
    # boot: leave the ESP, NVRAM and MokNew alone, and say nothing.
    status=$(krytis-secure-boot status --json --esp "$mnt" 2>/dev/null) || status=
    if ! printf '%s' "$status" | python3 -c 'import json,sys; sys.exit(json.load(sys.stdin).get("sealed") != "yes")' 2>/dev/null; then
        printf '==> Unsealed install on %s: Secure Boot chain not installed\n' "$disk"
    elif ! krytis-secure-boot update --esp "$mnt" --loader "$mnt/EFI/systemd/systemd-bootx64.efi" \
            --disk "$disk" --part "$part" --boot-next; then
        krytis_sb_fail "update failed on $esp"; rc=1
    elif ! word=$(krytis-secure-boot enroll --if-needed --esp "$mnt"); then
        krytis_sb_fail "enroll failed"; rc=1
    else
        case "$word" in
            queued|pending)
                # The password comes from part 2's status, which shows it only
                # while a request is pending; never copy it into this script.
                local password
                password=$(krytis-secure-boot status --json --esp "$mnt" 2>/dev/null |
                    python3 -c 'import json,sys; print(json.load(sys.stdin).get("mok_password", ""))' 2>/dev/null)
                if [ -n "$password" ]; then
                    krytis_sb_tell "Secure Boot: on the next boot, choose \"Enroll MOK\" and type the password: $password"
                else
                    krytis_sb_fail "a MOK request is $word, but status shows no password"; rc=1
                fi ;;
            trusted) krytis_sb_tell "Secure Boot is ready: this machine already trusts StarlitOS Krytis." ;;
            skipped) printf '==> Unsealed install on %s: no MOK queued\n' "$disk" ;;
            *) krytis_sb_fail "enroll printed an unexpected result: $word"; rc=1 ;;
        esac
    fi

    # FAT has no journal: flush before unmounting, as the BLS patch in
    # scripts/iso-install-fisherman.sh does (krytis-live-config.md § The
    # post-install BLS patch needs a sync before its ESP unmount).
    sync
    umount "$mnt" 2>/dev/null || printf 'krytis-secure-boot: umount %s failed\n' "$mnt" >&2
    rmdir "$mnt" 2>/dev/null || true
    return "$rc"
}
