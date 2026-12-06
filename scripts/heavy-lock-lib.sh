# shellcheck shell=bash
# The machine-wide heavy-job lock (AXEL.md § Builds and VM runs share the
# machine with other threads). Sourced by mise/tasks/heavy-lock and
# mise/tasks/remote-build, which also sends this file's text to the build
# host, so it must stand alone: no sourcing, no repo paths.
#
#   heavy_lock_take <name>      take the lock on fd 9, waiting if it is held
#   heavy_lock_run <cmd> [args] run a command (or shell function) as a child
#                               that holds no lock descriptor, and on TERM,
#                               HUP or INT stop its whole process tree and
#                               keep the lock until all of it has exited
#
# Tested by mise run heavy-lock-test.

HEAVY_LOCK="${KRYTIS_HEAVY_LOCK:-/var/tmp/krytis-heavy.lock}"
# A line only this library's text contains, to recognise shells running it.
HEAVY_LOCK_LIB_MARK='HEAVY_LOCK_LIB_MARK=heavy-lock-lib-v1'

# Heavy jobs started without the lock. QEMU counts only with "krytis" on its
# command line (every krytis VM task names a krytis disk, socket or work dir),
# so long-lived VMs that are not krytis jobs, such as materia bluefin-pilot
# guests, don't hold a waiter forever (#1920). The brackets keep the pattern
# from matching the shell that runs pgrep, but not a script that carries
# other text on its command line: use heavy_job_pids, not pgrep, to wait.
# KRYTIS_HEAVY_JOB_PATTERN replaces it, for heavy-lock-test.
# shellcheck disable=SC2034 # read by the scripts that source this
HEAVY_JOB_PATTERN="${KRYTIS_HEAVY_JOB_PATTERN:-[p]odman build --squash-all|[b]st .*build|[m]ise/tasks/(build|load-image|build-iso|chunkify|generate-disk|boot-test|boot-vm|iso-|[a-z0-9-]+-test)|[q]emu-system.*krytis}"

# The heavy jobs running now. Left out: this shell and its ancestors, and
# every process carrying this library's text on its command line.
# remote-build runs the library as `bash -c "<its text>"` on the build host,
# and in a regex `.` also matches a newline, so that command line matched
# `[b]st .*build` ("bst" in one comment, "build" in a later line). The build
# then waited on itself forever, and two remote builds on one host deadlocked:
# the second, queued for the lock, looked like a running job to the first,
# which held it. Such a shell is only a wrapper. The work it starts (mise,
# bst, podman, QEMU) has its own command line and still matches.
heavy_job_pids() {
    local self=" " p=$BASHPID q
    while [ -n "$p" ] && [ "$p" -gt 1 ] 2>/dev/null; do
        self="$self$p "
        p=$(sed -n 's/^PPid:[[:space:]]*//p' "/proc/$p/status" 2>/dev/null)
    done
    for q in $(pgrep -f "$HEAVY_JOB_PATTERN"); do
        case "$self" in *" $q "*) continue ;; esac
        # grep reads all of it: with -q it could exit early, and under the
        # caller's pipefail tr's SIGPIPE would fail the test on a long line.
        tr '\0' '\n' <"/proc/$q/cmdline" 2>/dev/null | grep -F "$HEAVY_LOCK_LIB_MARK" >/dev/null && continue
        echo "$q"
    done
}

# Why not plain `flock /var/tmp/krytis-heavy.lock <cmd>`: flock(1) opens the
# file with O_CREAT, and with fs.protected_regular=1 (the systemd default) the
# kernel refuses an O_CREAT open of a file another user owns in a sticky
# world-writable directory such as /var/tmp, even when the file exists. So the
# file is created world-writable only when missing and then opened read-only
# without O_CREAT. flock needs no write access.
#
# The path sits in a shared directory, so another user could plant a symlink
# there. The create uses noclobber, which makes it O_EXCL: it never follows a
# symlink, dangling or not, so nothing is created anywhere else. bash can't
# open with O_NOFOLLOW, so after the open the descriptor's file is compared
# with the path itself (lstat): a symlink, even one swapped in between the
# two, is refused rather than locked.
#
# KRYTIS_HEAVY_LOCK_HELD=1 is exported so a nested heavy-lock or remote-build
# doesn't take the lock again: from a child process that would wait on its
# own parent forever.
heavy_lock_take() {
    [ -e "$HEAVY_LOCK" ] || [ -L "$HEAVY_LOCK" ] ||
        (umask 000; set -C; : >"$HEAVY_LOCK") 2>/dev/null || true
    if [ -L "$HEAVY_LOCK" ]; then
        echo "$1: $HEAVY_LOCK is a symlink; refusing it. Remove it and retry." >&2
        return 1
    fi
    if ! exec 9<"$HEAVY_LOCK"; then
        # Not opened, so not locked: stop rather than run the job unlocked.
        echo "$1: cannot open $HEAVY_LOCK ($(stat -c '%U %A' "$HEAVY_LOCK" 2>/dev/null || echo missing))." >&2
        echo "  Every user who runs heavy jobs needs read access. Its owner can fix it: chmod 666 $HEAVY_LOCK" >&2
        return 1
    fi
    if [ "$(stat -L -c %d:%i "/proc/$BASHPID/fd/9" 2>/dev/null)" != "$(stat -c %d:%i "$HEAVY_LOCK" 2>/dev/null)" ]; then
        exec 9<&-
        echo "$1: $HEAVY_LOCK is not a plain file (a symlink?); refusing it. Remove it and retry." >&2
        return 1
    fi
    if ! flock -n 9; then
        echo "$1: another heavy job holds $HEAVY_LOCK; waiting for it to finish" >&2
        flock 9 || { echo "$1: cannot lock $HEAVY_LOCK" >&2; return 1; }
    fi
    export KRYTIS_HEAVY_LOCK_HELD=1
}

# Rootless podman's pause process holds the user namespace for every running
# container. Podman usually daemonizes it into its own scope, but not always:
# wherever it turns up, in the job's tree or its scope, never wait on it or
# signal it. It is catatonit in pause mode (-P); a container's catatonit init
# runs without -P and is tracked like any other process. Checked again every
# time, since a process found earlier can exec into it later.
_heavy_pause() {
    [ "$(cat "/proc/$1/comm" 2>/dev/null)" = catatonit ] || return 1
    tr '\0' '\n' <"/proc/$1/cmdline" 2>/dev/null | grep -x -- -P >/dev/null
}
_heavy_tree() {   # every descendant of $1, parents before children
    local p
    for p in $(pgrep -P "$1"); do
        _heavy_pause "$p" && continue
        echo "$p"
        _heavy_tree "$p"
    done
}
_heavy_alive() {  # $1 still exists and isn't a zombie
    local state
    state=$(awk '{print $3}' "/proc/$1/stat" 2>/dev/null) || return 1
    [ -n "$state" ] && [ "$state" != Z ]
}
# The job's own cgroup (#1929). Before running the job, its subshell moves
# itself into a new transient scope of the user's systemd manager, so every
# process it starts stays there, even one orphaned out of the process tree
# (a cleanup step that backgrounds work and exits at once). Without a user
# manager (a CI runner, a bare SSH login) the job just runs where it is, and
# only the process tree is tracked. KRYTIS_HEAVY_LOCK_NO_SCOPE=1 forces that.
_heavy_join_scope() {   # $1: unit name
    local _
    [ -z "${KRYTIS_HEAVY_LOCK_NO_SCOPE:-}" ] || return 0
    command -v busctl >/dev/null 2>&1 || return 0
    busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1 \
        org.freedesktop.systemd1.Manager StartTransientUnit 'ssa(sv)a(sa(sv))' \
        "$1" fail 2 PIDs au 1 "$BASHPID" CollectMode s inactive-or-failed 0 \
        >/dev/null 2>&1 || return 0
    # The move happens when systemd runs the job: wait for it before the job
    # starts, so nothing it forks is left behind in the old cgroup. It takes
    # milliseconds; after 10 s, say so and go on with the process tree only.
    for _ in $(seq 1 200); do
        grep -q "/$1\$" "/proc/$BASHPID/cgroup" 2>/dev/null && return 0
        sleep 0.05
    done
    echo "heavy-lock: $1 wasn't set up in 10 s; tracking the job by its process tree only" >&2
    return 0
}
_heavy_scope_procs() {   # the processes in the job's scope, if it has one
    local cg p
    cg=$(systemctl --user show -p ControlGroup --value "$_heavy_scope" 2>/dev/null) || return 0
    [ -n "$cg" ] || return 0
    while read -r p; do
        _heavy_pause "$p" || echo "$p"
    done <"/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null || true
}
_heavy_add() {   # append the PIDs not yet tracked to _heavy_pids, once each
    local q
    for q in "$@"; do
        case " $_heavy_pids " in *" $q "*) ;; *) _heavy_pids="$_heavy_pids $q" ;; esac
    done
}
# Add the descendants of every live tracked process, and every process in the
# job's scope, to _heavy_pids. Re-run at every poll, so a process the job
# starts while it shuts down is waited for as well. Those are not sent TERM:
# they are usually the job's own cleanup (remote-build's rex block close,
# e2e_qemu_stop), and they get KILL only if the grace period runs out.
# Without a scope, one that forks and leaves the tree between two polls is
# not tracked; nor, either way, is a daemon that left on purpose (podman's
# pause process, a root QEMU started through a privilege-escalation service).
_heavy_refresh() {
    local p
    for p in $_heavy_pids; do
        # shellcheck disable=SC2046 # split the PID list on purpose
        if _heavy_alive "$p"; then _heavy_add $(_heavy_tree "$p"); fi
    done
    # shellcheck disable=SC2046
    _heavy_add $(_heavy_scope_procs)
}
# The processes still alive: the tracked ones, and whatever is in the scope
# right now. The scope is read last, so a tracked process that forked and
# exited after the refresh still shows up here through its child.
_heavy_left() {
    local p left=""
    for p in $_heavy_pids; do
        if _heavy_alive "$p" && ! _heavy_pause "$p"; then left="$left $p"; fi
    done
    for p in $(_heavy_scope_procs); do
        case " $left " in *" $p "*) ;; *) if _heavy_alive "$p"; then left="$left $p"; fi ;; esac
    done
    echo "$left"
}
# Every command here tolerates failure: under the caller's `set -e` a kill of
# a process that has just exited would end the shell and drop the lock early.
_heavy_stop() {   # $1: exit status
    trap '' TERM HUP INT
    local n left grace="${KRYTIS_HEAVY_LOCK_GRACE:-60}"
    # Each process gets one TERM: the tree and the scope overlap, and a second
    # TERM can cut short a job's own cleanup.
    _heavy_pids=""
    # shellcheck disable=SC2046 # split the PID lists on purpose
    _heavy_add "$_heavy_child" $(_heavy_tree "$_heavy_child") $(_heavy_scope_procs)
    # shellcheck disable=SC2086
    kill -TERM $_heavy_pids 2>/dev/null || true
    n=0
    while [ "$n" -lt $((grace * 5)) ]; do
        _heavy_refresh
        left=$(_heavy_left)
        [ -z "$left" ] && break
        [ "$n" = 0 ] && echo "heavy-lock: stopping the job; the lock is released once it has exited" >&2
        n=$((n + 1))
        sleep 0.2
    done
    if [ -n "$left" ]; then
        echo "heavy-lock: still running after ${grace}s, sending KILL:$left" >&2
        # shellcheck disable=SC2086
        kill -KILL $left 2>/dev/null || true
    fi
    # Hold the lock for as long as any of the job is alive, even if KILL
    # failed (a root process this user can't signal) or TERM was ignored.
    # Releasing it early would let the next heavy job overlap this one.
    n=0
    while :; do
        _heavy_refresh
        left=$(_heavy_left)
        [ -z "$left" ] && break
        [ $((n % 60)) = 0 ] && echo "heavy-lock: holding the lock until these exit (stop them as root if needed):$left" >&2
        n=$((n + 1))
        sleep 1
    done
    wait "$_heavy_child" 2>/dev/null || true
    exit "$1"
}

# The job runs as a child so that a signal to this shell (closing a Rex pane,
# Ctrl-C, `rex block close`) can stop the whole job, not just the direct
# child: a QEMU, bst or podman load started under it would otherwise keep
# running unlocked. The tree is signalled process by process rather than
# through a process group, because a job moved out of the terminal's
# foreground group would be stopped by SIGTTIN at a PIN prompt. A
# privilege-escalation wrapper passes TERM on to its root command, and the
# wait sees root processes through /proc. Processes that daemonized out of the
# tree (rootless podman's pause process) are left alone, and since the job
# never inherits fd 9 they can't keep the lock. SIGKILL can't be caught:
# `kill -9` on the holder releases the lock while the job runs on, so stop a
# job with TERM. The explicit `<&0` keeps stdin: a backgrounded command in a
# non-interactive shell otherwise reads /dev/null. A shell function runs in a
# subshell, which doesn't inherit EXIT traps: set them inside the function.
# Call heavy_lock_run plainly, not from ||, &&, if or !: bash turns off set -e
# for everything those run, the job included, so a failing step in a function
# job would carry on.
heavy_lock_run() {
    local rc=0
    _heavy_scope="krytis-heavy-$BASHPID-$RANDOM.scope"
    { _heavy_join_scope "$_heavy_scope"; "$@"; } 9<&- <&0 &
    _heavy_child=$!
    trap '_heavy_stop 143' TERM
    trap '_heavy_stop 129' HUP
    trap '_heavy_stop 130' INT
    wait "$_heavy_child" || rc=$?
    trap - TERM HUP INT
    return "$rc"
}
