#!/usr/bin/bash
set -u

stay_awake() {
    echo "Skipping unplug sleep ($1)"
    exit 0
}

# Poll briefly for USB-C and the battery to catch up with ACPI. Recheck
# everything on each poll so opening the lid or docking cancels the action.
for attempt in {1..7}; do
    if (( attempt > 1 )); then sleep 0.5; fi
    reply=$(busctl --system --timeout=3 get-property org.freedesktop.login1 \
        /org/freedesktop/login1 org.freedesktop.login1.Manager \
        LidClosed Docked OnExternalPower HandleLidSwitch BlockInhibited \
        HoldoffTimeoutUSec PreparingForSleep) || stay_awake "logind unavailable"
    mapfile -t state <<<"$reply"
    (( ${#state[@]} == 7 )) || stay_awake "incomplete reply"
    [[ ${state[0]} == 'b true' && ${state[1]} == 'b false' ]] || stay_awake "open lid or docked"
    [[ ${state[6]} == 'b false' ]] || stay_awake "sleep in progress"
    [[ ${state[4]} =~ ^s\ \"[a-z:-]*\"$ && ${state[4]} != *handle-lid-switch* ]] ||
        stay_awake "lid inhibited or unknown"
    case ${state[2]} in
        'b true') continue ;;
        'b false') ;;
        *) stay_awake "unknown power" ;;
    esac

    [[ ${state[5]} =~ ^t\ ([0-9]+)$ ]] || stay_awake "unknown holdoff"
    holdoff=${BASH_REMATCH[1]}
    resume=0.00
    if [[ -e /run/krytis-lid-resume ]]; then
        read -r resume </run/krytis-lid-resume || stay_awake "unknown resume time"
    fi
    read -r now _ </proc/uptime || stay_awake "unknown uptime"
    [[ $now =~ ^[0-9]+\.[0-9]{2}$ && $resume =~ ^[0-9]+\.[0-9]{2}$ ]] ||
        stay_awake "invalid timestamp"
    (( (10#${now/./} - 10#${resume/./}) * 10000 >= holdoff )) || stay_awake "lid holdoff"

    [[ ${state[3]} =~ ^s\ \"(suspend|hibernate|hybrid-sleep|suspend-then-hibernate|sleep)\"$ ]] ||
        stay_awake "lid action is not sleep"
    action=${BASH_REMATCH[1]}
    echo "Closed lid on battery, requesting $action"
    # A successful request replaces this process, ending the polling loop.
    # shellcheck disable=SC2093
    exec systemctl --check-inhibitors=no "$action"
done
stay_awake "external power"
