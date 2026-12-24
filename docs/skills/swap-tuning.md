# Swap: zram first, then a swapfile

Krytis swaps to **zram0** (half of RAM, zstd) and, only once that is full, to a **disk
swapfile** at `/var/swap/swapfile` (half of RAM). **zswap is off.** #510's plan calls this
arm `hybrid`. `elements/config/swap.bst` ships all of it, and `mise run swap-audit` checks
it in every image `mise run build` makes.

| Piece | Where | What it does |
|---|---|---|
| zswap off | `files/swap/50-zswap.toml` → `/usr/lib/bootc/kargs.d/` | `zswap.enabled=0`; the kernel default is on |
| zram0 | `files/swap/zram-generator.conf` → `/usr/lib/systemd/`, plus freedesktop-sdk-extra's `components/zram-generator.bst` | `ram / 2`, zstd, priority 100 |
| sysctls | `files/swap/60-krytis-swap.conf` → `/usr/lib/sysctl.d/` | `vm.swappiness = 100`, `vm.page-cluster = 0` |
| swapfile creation | `krytis-swapfile-init.service` → `/usr/libexec/krytis-swapfile-init` | first boot: own btrfs subvolume `/var/swap`, `btrfs filesystem mkswapfile` at MemTotal / 2 |
| swapfile activation | `var-swap-swapfile.swap`, linked from `swap.target.wants/` | `swapon` at boot, priority 10 |
| hibernation off | `files/swap/50-krytis-no-hibernate.conf` → `/usr/lib/systemd/sleep.conf.d/` | `AllowHibernation=no`, `AllowHybridSleep=no`, `AllowSuspendThenHibernate=no` (#1751) |
| live check | `mise run boot-test` | zswap `N`, `/dev/zram0` at 100 and the swapfile at 10 in `/proc/swaps`, sysctls, logind `Can*Hibernate*` = `no`, UPower critical action `Sleep` (or `PowerOff`), never a hibernate mode |

## The decisions (#510)

The rules were fixed before any data, in
`docs/plans/2026-10-13-zram-vs-zswap-evaluation.md`. The data is in #510:
[step-1 checkpoint](https://github.com/starlit-os/krytis/issues/510#issuecomment-7082952294),
[first decision](https://github.com/starlit-os/krytis/issues/510#issuecomment-7083038858),
[disk wear](https://github.com/starlit-os/krytis/issues/510#issuecomment-8039121140).

| Stack | Shipped | Why it went |
|---|---|---|
| zswap stacked on zram0, no disk swap | until 2026-11-22, by accident | On 2026-11-21 `melog` (31 GiB RAM) filled all 15.6 GiB under real work (8 GiB QEMU VMs, Steam, a `zig` build), and the kernel OOM killer fired three times. |
| zram0 alone | never | The same fixed cap with nothing behind it (rule 2: zram was ≥ 80 % full in 168 samples). |
| zswap in front of the swapfile | from 2026-11-22 | Disk wear (rule 4). From 2026-11-25 to 2026-12-24 `melog` wrote 12.5 GiB per 24 h sampled against a 10 GiB/day cap, 55.4 GiB on the worst day. `adora` wrote 0.07 GiB. |
| zram0, then the swapfile | current | |

**Why zswap wore the disk:** its shrinker writes cold pages back while there is still room,
so the swapfile sees traffic long before memory runs out. zram0 has no writeback here, so
nothing reaches the disk until zram0 is full.

**What `hybrid` gives up:** once zram0 is full, the *newest* evicted pages go to the
swapfile, while the cold ones stay in RAM. zswap did it the right way round. If a full
zram0 turns out to be common, that cost is what to measure.

**Open: `hybrid`'s own disk writes are not measured yet.** Keep the sampler running after
the switch and compare `summary`'s `of it to disk` with rule 4, not `swap-out to backing dev`:
`pswpout` also counts pages written to zram0. The sampler records zram0's own writes
(`zram_wr_sectors`) and `summary` subtracts them. Logs from an older sampler with zram0
active show `-` there, so **reinstall the sampler** (`mise run swap-eval-sampler:install`)
on each machine when it boots the new image.

## zswap stacked on zram

zswap is a cache in front of whatever swap device exists. With zram as that device, every
evicted page is compressed into zswap's pool. When the pool fills or its shrinker runs, the
page is decompressed and written to zram, which compresses it again. That is double the CPU
for no extra capacity. The ArchWiki zram page tells users to disable zswap when using zram,
and CachyOS's `30-zram.rules` does exactly that when zram0 appears.

Krytis ran this way for months without any commit choosing it:

- zswap was on because the CachyOS kernel has `CONFIG_ZSWAP_DEFAULT_ON=y`.
- zram came from gnome-build-meta's zram-generator element.
- `config/desktop-udev.bst` ported CachyOS-Settings but left out `30-zram.rules`, claiming
  it "conflicts with zram-generator". That was wrong: the rule was the fix.

dakota did the same thing from the other direction. Its #1131 meant to replace zram with
zswap, but the empty `zram-generator.conf` lost a BuildStream staging race to
gnome-build-meta's, and dakota images then ran both (fixed in dakota `53952c7`, #1262).

**So never leave swap to a default.** `50-zswap.toml` turns zswap off by karg, and
`swap-audit` fails if that karg goes missing, if another file sets `zswap.*`, or if another
zram-generator config overrides krytis's. The karg does the job of CachyOS's
`30-zram.rules`: it holds from boot, before zram0 exists, and leaves one place to check.

## The live ISO masks zram0's swap units

The live session's root is a read-only btrfs seed with a **zram0 device added as its
writable half** (`files/live-iso/initrd/sprout`). The image's `zram-generator.conf` names
that same device as swap. So `LIVE_MASKS` in `files/live-iso/build.py` masks
`systemd-zram-setup@zram0.service` and `dev-zram0.swap`, next to the swapfile units. If
zram0 is ever renamed in one place, change the other.

## The kernel compiles in the swap sysctls

`vm.swappiness = 100` and `vm.page-cluster = 0` were never set by any file in the image.
The CachyOS kernel compiles them in (checked against the `cachyos-7.2.9-2` source tree):

- `vm_swappiness = 100` sits under `#ifdef CONFIG_CACHY` in `mm/vmscan.c`. Mainline uses 60.
- `page_cluster = 0` is set unconditionally in `swap_setup()` in `mm/swap.c`. Mainline uses 3.
- MGLRU's `min_ttl_ms = 100` also sits under `CONFIG_CACHY`. When the working set of the
  last 100 ms doesn't fit in memory, it invokes the OOM killer. That is kswapd calling
  `out_of_memory()` from `lru_gen_age_node()` (re-checked in `cachyos-7.3.5-2`, #1752), and
  it is why every 2026-11-21 kill read `kswapd0 invoked oom-killer`. oomd's swap kill on
  `app.slice` now acts first (`desktop.md` § systemd-oomd); this path stays the backstop.

`core/linux-cachyos.bst` repackages whatever CachyOS builds, so a kernel bump can change any
of these without a krytis commit. `60-krytis-swap.conf` pins the first two, at the values
#510 measured. `min_ttl_ms` is not pinned. `swap-audit` fails if any other sysctl.d file
sets the two pinned keys.

## Swapfile on btrfs: what `krytis-swapfile-init` has to get right

- **It needs its own subvolume.** btrfs refuses to snapshot a subvolume that holds an active
  swapfile, so `/var/swap` is created with `btrfs subvolume create`, not `mkdir`.
- **Use `btrfs filesystem mkswapfile`** (btrfs-progs ≥ 6.1; the image ships 7.1). It sets
  NOCOW on the empty file and allocates real extents. A plain `fallocate`'d file fails
  `swapon`, and NOCOW also keeps the root's `compress=zstd:1` (#1719) off the file. xfs and
  ext4 take the `dd` + `mkswap` fallback; xfs rejects unwritten extents ("swapfile has
  holes").
- **`DefaultDependencies=no`** on the init service. With default dependencies it gets
  `After=sysinit.target`, while `swap.target`, which pulls it in through the `.swap` unit,
  completes *before* `sysinit.target`. systemd breaks that cycle by dropping the swap unit
  (dakota `53952c7`).
- **Enable it with a static `swap.target.wants` symlink, not a preset.** Presets apply only
  on first boot (an empty machine-id), so machines already installed would never get the
  swapfile.
- **Nothing under `/var` in the image.** bootc lints against it, so the subvolume and file
  are created at runtime.
- **Free space comes from `stat -f`, not `df`.** uutils `df` rejects `-P` together with
  `--output`. The script skips (exit 0) with less than size + 4 GiB free, and on
  filesystems that can't hold a swapfile (overlayfs under `podman run`, virtiofs). Without
  the swapfile the machine has only zram0, with its fixed cap.

A machine that ran `mise run swap-eval arm zswap` or `hybrid` already has `/var/swap` and
`/var/swap/swapfile` from the evaluation. The init script sees the file and leaves it alone.
The evaluation created it at the same path and the same default size.

## A swapfile makes hibernation reachable, so it is off (#1751)

zram doesn't count as a hibernation target. On the zram image, logind returned `na` for
`CanHibernate`, `CanHybridSleep` and `CanSuspendThenHibernate` (`melog`, 2026-11-22). A
disk swapfile can change that, and UPower would then act on it. It ships
`CriticalPowerAction=Auto`.

**Don't trust the comment in `/etc/UPower/UPower.conf`.** It says Auto tries HybridSleep,
then Hibernate, then PowerOff. In upower 1.91.5, `up_backend_get_critical_action()`
(`src/linux/up-backend.c`) maps Auto to logind's `Sleep()`, and logind chooses the
mode from `SleepOperation=` (default `suspend-then-hibernate suspend`). `GetCriticalAction`
returned `Sleep` on the zram image too (2026-11-23), so critical battery has always
suspended on krytis; it never powered off. With a swapfile, `Sleep()` would pick
suspend-then-hibernate. Nothing on krytis has tested resume: through LUKS +
FIDO2, after `bootc` staged an update, or from the sealed UKI. The initrd does carry
`systemd-hibernate-resume`.

So `config/swap.bst` ships `50-krytis-no-hibernate.conf` with all three `Allow*=no`
(decision on #1751, option A). logind then reports `no` for all three, and UPower's
`Sleep()` can only suspend, as before the swapfile.
- `swap-audit` fails if any other `sleep.conf`/`sleep.conf.d` file sets those keys.
- `boot-test` checks that logind reports `no` (not `na`) and that UPower's
  `GetCriticalAction` is `Sleep` or `PowerOff`, never `Hibernate` or `HybridSleep`.
- A user who wants hibernation can opt in with a later-sorting drop-in under
  `/etc/systemd/sleep.conf.d/`, at their own risk.
- Supporting it properly (a swapfile ≥ RAM, a resume test through LUKS, staged
  updates, the UKI) is #1755.

## Testing it

- `mise run swap-audit` reads the files in the image. It runs `krytis-swapfile-init`
  inside the container, where overlayfs makes it skip, and checks that it exits 0.
- `mise run boot-test` checks the live result. Its swap line prints `init_log=`, the init
  service's last journal line, so a skip says why.
- **The test disk has to hold the swapfile.** The script needs RAM/2 + 4 GiB free on
  `/var`, which is 8 GiB for `boot-test`'s 8 GiB guest. On the old 15G test disk, the
  6.6 GiB payload left about 7.4 GiB, so the script skipped correctly and the check
  failed on the disk, not the image (2026-11-22). `boot-test` now creates a 24G sparse
  disk. A real install on a disk that small gets no swapfile either, and the init
  service's journal line says so.

## Measuring: `mise run swap-eval`

`swap-eval` (`snapshot`, `sample`, `summary`, `arm`, `pressure`) still works. On the current
image, its sample rows report the arm as **`hybrid`**. `zswap` rows are from the image
between 2026-11-22 and that switch, and `shipped` means the pre-#510 stack (zswap on zram). Install the sampler once per machine with
`mise run swap-eval-sampler:install`, and every login samples on its own
([`mise.md`](mise.md) § A task that installs a user unit runs a copy, not the checkout).

**Record `app.slice`'s PSI, not only the system's (#1752).** oomd compares
`ManagedOOMMemoryPressureLimit=` with the monitored cgroup's own `memory.pressure`, so the
system-wide `psi_full_avg10` can't say whether oomd came close. Rows carry
`app_psi_full_avg10`, `app_psi_full_total_us` and `app_swap_k` from
`user@$UID.service/app.slice`, and `summary` adds `max app full avg10` and the number of
samples at or over 50 % (`OOMD_LIMIT`, `config/oomd.bst`'s limit). They are appended at the
end of the row. A log started by an older sampler keeps its 22-column header even after a
newer one appends 25-column rows in the same boot, so `summary` reads `app_*` only where the
header names it, and resets its column map for each file. **The installed sampler is a
copy:** run `mise run swap-eval-sampler:install` again after pulling, or rows stay
22 columns wide (`swap-eval-sampler:status` says whether the copy is current).

**A 30 s row can miss what oomd acts on.** oomd polls far more often than the sampler. On
2026-12-08 it marked a cgroup for killing at 90.5 % RAM used, while the nearest rows read
84.4 % and 79.9 % (#1752). Take oomd's "Marked … for killing" line as the record of target
selection, not of a completed kill. A kill is shown only by the unit's exit with an
`oom-kill` result (`desktop.md` § systemd-oomd). Read the rows as the trend around it. Swap held by tmpfs (`/tmp`) is invisible in the rows and isn't freed by
any kill. As of 2026-12-08 it is tracked in #1986.

**Count OOM kills across boots with `_TRANSPORT=kernel`, not `-k`.** `journalctl -k` implies
`-b` and reads only the current boot. The first step-1 checkpoint reported "0 kernel OOM
kills" from `journalctl -k --since 2026-10-13` while the previous boot held three. Use
`journalctl _TRANSPORT=kernel --since <date> -g 'invoked oom-killer'`. `swap-eval
snapshot`'s counter used `-k` too, until #510's decision PR fixed it.
