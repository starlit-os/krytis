#!/usr/bin/env bash
# Provisions OS packages and the actions-runner binary on the always-on
# Debian CI VPS (issue #794). Copied to the box and run by
# `mise runner-vps:install` — see mise/tasks/runner-vps/install.
#
# Unlike Containerfile.runner (a privileged Podman container isolating the
# runner on a shared local dev workstation), this installs directly on a
# dedicated, single-purpose VM: the VM itself is the isolation boundary, so
# there's no container layer to build or maintain. Runs as root — the VM has
# no other tenant, matching the design note in issue #794.
set -euo pipefail

RUNNER_VERSION="${1:?usage: provision.sh <runner-version>}"
RUNNER_HOME="/opt/actions-runner"

echo "==> apt-get update..."
apt-get update -qq

# Same package set as Containerfile.runner's apt list (bubblewrap + BST's
# native-dep set from mise.toml's [bootstrap.packages] apt: entries), plus
# podman, and what else the workflows on this box run on the host.
# nftables is required, not optional, despite apt only listing it as a
# netavark Recommends: --no-install-recommends never pulls it in on its
# own, but netavark (podman's default rootful network backend on Debian)
# has dropped iptables support and defaults to the nftables firewall
# driver, so the `nft` binary has to be present explicitly. Without it even
# a plain `podman run --privileged` with no custom network fails at
# CNI/netavark setup:
#   Error: netavark: nftables error: unable to execute nft: No such file or
#   directory (os error 2)
# (see docs/skills/ci-runner.md, issue #882).
# Deliberately NOT pinned to 4.9.3: docs/skills/ci-runner.md's own
# 2026-08-12 follow-up (docs/plans/done/2026-08-12-verify-baked-composefs-digest.md)
# found 4.9.3 and 5.8.2 both produce byte-identical, correctly-booting sealed
# images once `verify-composefs-digest` checks the digest directly — the
# version-pinning premise issue #794 cites (#524) was itself reverted by
# #527. Whatever Debian trixie's apt carries is fine.
# skopeo: build-live-iso.yml copies the published image with it, checking the
# signature against the repo's policy (mise/tasks/build-live-iso). Trixie's
# 1.18.0 handles that policy.
# procps: `vmstat`, which bench-cold-build.yml samples CPU steal, iowait and
# swap with. Debian marks it `important`, not `required`, so a minimal cloud
# image need not carry it.
apt-get install -y -qq --no-install-recommends \
    bubblewrap \
    bzip2 \
    gzip \
    lzip \
    xz-utils \
    patch \
    curl \
    git \
    ca-certificates \
    jq \
    sudo \
    podman \
    nftables \
    skopeo \
    procps

# Swap: Contabo's Debian image (the box until #1145) shipped none at all, which
# turns any RAM spike into an immediate kernel OOM kill rather than a slowdown.
# That is not hypothetical: the runner unit was OOM-killed twice inside 24h
# (2026-09-11 11.4G peak, 2026-09-12 11.1G peak, both against 11GiB total),
# taking the runner offline for 18h the first time. cache-warm.yml now bounds
# build concurrency to fit in RAM; this is the backstop for whatever that
# estimate misses. Sized at 8G, which costs little on the one.com box's 394G
# disk. Idempotent: re-running install must not corrupt live swap.
SWAPFILE=/swapfile
if ! swapon --show=NAME --noheadings 2>/dev/null | grep -qx "${SWAPFILE}"; then
    if [ ! -f "${SWAPFILE}" ]; then
        echo "==> Creating 8G ${SWAPFILE}..."
        fallocate -l 8G "${SWAPFILE}"
        chmod 600 "${SWAPFILE}"
        mkswap "${SWAPFILE}" >/dev/null
    fi
    echo "==> Enabling ${SWAPFILE}..."
    swapon "${SWAPFILE}"
else
    echo "==> ${SWAPFILE} already active — skipping."
fi
if ! grep -qs "^${SWAPFILE}[[:space:]]" /etc/fstab; then
    echo "${SWAPFILE} none swap sw 0 0" >> /etc/fstab
fi

# Swap is emergency headroom for a build box, not a paging tier to live in:
# the default swappiness of 60 would push a long build's working set out to
# disk and slow every run down. 10 keeps it reserved for real pressure.
if [ "$(cat /proc/sys/vm/swappiness)" != "10" ]; then
    echo 'vm.swappiness=10' > /etc/sysctl.d/99-krytis-runner-swappiness.conf
    sysctl -q -w vm.swappiness=10
fi

mkdir -p "${RUNNER_HOME}"
cd "${RUNNER_HOME}"

if [ ! -x ./config.sh ]; then
    echo "==> Downloading actions-runner v${RUNNER_VERSION}..."
    curl -fsSL -o /tmp/actions-runner.tar.gz \
        "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz"
    tar xzf /tmp/actions-runner.tar.gz -C "${RUNNER_HOME}"
    rm /tmp/actions-runner.tar.gz

    echo "==> Installing runner's own dependencies (.NET runtime, libicu, ...)..."
    ./bin/installdependencies.sh
else
    echo "==> ${RUNNER_HOME}/config.sh already present — skipping download."
fi

# The runner refuses to start as root without this. Written into .env (not
# just exported here) because runsvc.sh — the script the systemd service
# installed by svc.sh actually execs — sources .env itself; an export in
# this script's shell would not reach that later, separate process tree.
if ! grep -qxF 'RUNNER_ALLOW_RUNASROOT=1' .env 2>/dev/null; then
    echo 'RUNNER_ALLOW_RUNASROOT=1' >> .env
fi

echo "==> Provisioning complete. Run 'mise runner-vps:register' next."
