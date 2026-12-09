# Make oomd catch swap exhaustion

**Issue:** #1752 · **Status (2026-12-08): done.** Steps 0–7 and wrap-up steps W1–W6 are
complete. The tmpfs follow-up is #1986. Follows #510 and #1216.

## What happened

On 2026-11-21 `melog` (31 GiB RAM, zram-only swap at the time) used all 15.6 GiB of swap
from about 12:27 to 18:01. The kernel OOM killer fired three times. **systemd-oomd
did nothing**: `journalctl _COMM=systemd-oomd` is empty for that afternoon.

| time | victim | `task_memcg` | free swap |
|---|---|---|---|
| 16:10:10 | `steamwebhelper` | `app.slice/app-flatpak-com.valvesoftware.Steam-….scope` | 112 kB |
| 16:15:18 | `qemu-system-x86` (4.8 GiB RSS) | `app.slice/rex.service/terminal-01a1fa58-…` | 200 kB |
| 16:27:39 | `zig` (11.3 GiB RSS) | `app.slice/rex.service/terminal-01a1fe92-…` | 32 kB |

Source: `journalctl _TRANSPORT=kernel --since '2026-11-21 16:00' -g 'oom-kill:|Free swap'`.
Use `_TRANSPORT=kernel`, not `-k`, which reads only the current boot
(`docs/skills/swap-tuning.md`).

## What is known

- **What oomd is armed with** (`config/oomd.bst`, #1216): `ManagedOOMMemoryPressure=kill`
  on every user's `app.slice`, at 50 % for 20 s. No swap kill. The reason given was that a
  `-.slice` swap kill killed browsers on a responsive desktop (Ubuntu LP: #1972159), and
  that a swap kill would depend on #510's choice of backend. That choice is now made.
- **oomd's pressure test is PSI `full avg10`** (`oomd.conf(5)`, systemd 262.2). The
  highest *system-wide* `full avg10` that `swap-eval` sampled that day was 30.36, well
  under 50 %. `app.slice`'s own PSI was not recorded.
- **Only leaf cgroups are candidates**, plus any with `memory.oom.group=1`
  (`systemd-oomd.service(8)`). A kill under `rex.service` takes one terminal's cgroup, not
  every terminal.
- **`ManagedOOMSwap=kill`** acts on the system-wide swap figures. Once swap use passes
  `SwapUsedLimit=` (default 90 %), it kills the eligible descendant with the most swap,
  starting with those using more than 5 % of total swap.
- **systemd 261 added `oomd.conf` rulesets** with `Action=kill-all|kill-by-pgscan|kill-by-swap`.
  #1216 predates them. Read the whole `oomd.conf(5)` section before choosing.
- **All three kills say `kswapd0 invoked oom-killer`.** An allocation that fails names the
  allocating task. kswapd invoking the killer matches MGLRU's `min_ttl_ms` protection, which
  the CachyOS kernel sets to 100 ms (`#ifdef CONFIG_CACHY`, #510 step 0, mainline 0). When
  every generation is younger than `min_ttl_ms`, kswapd calls `out_of_memory()` to keep the
  working set. **Confirm this in `mm/vmscan.c` (`lru_gen_age_node`) of the shipped kernel
  before relying on it.** If it holds, the kernel's MGLRU path is the backstop that actually
  fired, and it picks single processes by `oom_score_adj` (`steamwebhelper` had 300).

## Steps

- [x] **0. Confirm the MGLRU reading.** Check `lru_gen_age_node()` in the `cachyos-<ver>`
  tree that `core/linux-cachyos.bst` repackages, and record the line on #1752. If kswapd
  doesn't call `out_of_memory()` there, find out what did.
  Result (2026-11-24, #1752 comment): it holds. `CachyOS/linux` tag `cachyos-7.3.5-2`
  `mm/vmscan.c` L4213–4217 sets `lru_gen_min_ttl = 100` under `CONFIG_CACHY` (jiffies;
  `CONFIG_HZ=1000`), and `lru_gen_age_node()` (L4219, kswapd only) calls `out_of_memory()`
  when no memcg's oldest generation is older. `cachyos-7.3.4-1` is identical.
- [x] **1. Record `app.slice` pressure in `swap-eval sample`.** Append columns at the end
  of the row, so older logs still parse:
  - `app_psi_full_avg10` and `app_psi_full_total_us` from
    `/sys/fs/cgroup/user.slice/user-$UID.slice/user@$UID.service/app.slice/memory.pressure`
  - `app_swap_k` from that cgroup's `memory.swap.current`

  `summary` gains `max app full avg10` and `samples ≥ 50 % app full`. Both machines already
  sample on every login (#1748), so this data arrives without anyone starting anything.
  Skill entry: `docs/skills/swap-tuning.md` § Measuring.
- [x] **2. Add a swap-exhaustion scenario to `mise run oomd-test`.** The task already boots
  the image, starts a lingering user's manager and runs a python3 hog in `app.slice`
  (`docs/skills/desktop.md` § systemd-oomd, "Proof run"). Its existing hog uses
  `MemoryHigh=128M` and proves the pressure kill. Add `--scenario swap`, which runs the hog
  with no `MemoryHigh=` and fills RAM and then swap (the VM gets its #1750 swapfile).
  Keep the four lessons that section records (`setpriv` instead of `runuser`, no
  `tail /dev/zero`, `MemoryHigh=` rather than `MemoryMax=`, root's `app.slice` is listed
  too). The new scenario has three parts:
  - **fast:** one process allocating and touching anonymous memory at about 1 GiB/s.
  - **slow:** four processes, each growing about 50 MiB/s, which is closer to 2026-11-21.
  - **canary:** the existing `session.slice` canary also logs how late it wakes every
    100 ms. That is the responsiveness proxy, since the VM has no desktop.

  For each run, record: which mechanism killed (oomd's `Marked … for killing` line,
  `invoked oom-killer` and whether it was kswapd or a task), which cgroup, time from swap
  ≥ 90 % to the kill, the canary's worst wake-up delay, and `app.slice` `full avg10` at the
  kill. Skill entry: `docs/skills/desktop.md` § systemd-oomd, "Proof run".
  Result (2026-11-24): `--oomd <config>`, `--parts`, `--runs` and `--results` added;
  `--reuse-disk` of one `generate-disk --size 24G` disk runs the matrix without root. Trial
  on image `26.08.202611232111`, `--oomd current`: both parts were killed by the kernel
  (`kswapd0 invoked oom-killer`) 1.6 s and 4.2 s after swap reached 90 %, oomd logged
  nothing, and the canary's worst wake-up was 28 ms (fast) and 409 ms (slow). That is the
  2026-11-21 pattern.
- [x] **3. Run the matrix on the #1750 image** (zswap + swapfile), 3 runs per cell, each
  scenario under each config, applied as runtime drop-ins in the VM:
  - **current:** pressure kill on `app.slice` at 50 %/20 s
  - **+swap:** also `ManagedOOMSwap=kill` on `app.slice` (system `SwapUsedLimit=90%`)
  - **ruleset:** an `oomd.conf` ruleset with `Action=kill-by-swap` scoped to `app.slice`,
    if `oomd.conf(5)` allows that scoping
  - **lower pressure:** pressure kill at 30 %/10 s

  Result (2026-11-24, image `26.08.202611232111`, #1752 comment 7141598240): no config
  broke rule 1. Median seconds from swap ≥ 90 % to the kill, fast / slow: current 1.4 /
  11.6 (kernel, kswapd0), +swap ≤ 0 / 1.4 (oomd), ruleset 0.6 / 1.0 (oomd), lower
  pressure 1.6 / 10.5 (kernel). The canary's worst wake-up stayed under 1 s in all 24 runs.
  `app.slice` `full avg10` at the kill was about 0 on the slow part.
- [x] **4. Decide**, using rules fixed now, before any data:
  1. A config is disqualified if it ever kills anything outside `app.slice`, or kills
     `rex.service` or a `session.slice` unit as a whole.
  2. Among the rest, prefer the one whose kill comes first (lowest median time from swap
     ≥ 90 %) **and** that keeps the canary's worst wake-up delay under 1 s. It must win
     both by more than its run-to-run spread.
  3. If nothing beats **current** that way, keep **current**. Document MGLRU and the kernel
     as the swap-exhaustion backstop in `docs/skills/desktop.md` § systemd-oomd and
     `swap-tuning.md`, and close #1752 there.
  4. Record the decision and the matrix on #1752 (Design Gate: what gets killed is
     user-visible).

  Result: **+swap** and **ruleset** both beat current on the slow part by far more than
  the spread, and tie with each other. The maintainer chose **+swap** (2026-11-24): it also
  needs RAM nearly gone, needs no rules file, shows in `oomctl`, and oomd logs its victim.
- [x] **5. Implement** the chosen config in `config/oomd.bst`, and rewrite its header's
  "Deliberately NOT armed" paragraph if the swap-kill reasoning changes. Extend
  `swap-audit`, or add an oomd assertion to `boot-test`, so the unit properties are checked
  in the image (`systemctl --user show app.slice -p ManagedOOMSwap`). Verify with
  `mise run build`, `mise run boot-test` and `mise run oomd-test --scenario swap`.
  Result (2026-11-24, image `26.08.202611241927`): `ManagedOOMSwap=kill` added to
  `10-krytis-oomd.conf`; `swap-audit` checks it and that no `oomd.conf` sets
  `SwapUsedLimit=`; `oomd-test` asserts the property and the swap-monitored list (`--oomd
  pre1752` turns it off for comparisons). `build --push` passed every gate, `boot-test`
  passed, `oomd-test` (pressure) passed, and `oomd-test --scenario swap --runs 3` passed
  with oomd's swap kill acting in 6/6 runs, 0–2.5 s after swap reached 90 %.
- [x] **6. Field check:** after both machines upgrade, keep sampling for 5 working days. Any
  kill goes on #1752 with its oomd or kernel journal line and the `app.slice` columns from
  step 1.
  Result, melog (collected 2026-12-08, read-only; § Step 6 evidence below): **passes.** No
  kernel OOM kill at all from 2026-11-25 to 2026-12-08. In the 5-day window swap never
  reached 90 % together with RAM, so nothing should have acted and nothing did. After the
  window swap stayed at 90–100 % for most of a week with RAM free, and oomd correctly held
  off. On 2026-12-08 18:40:19 RAM crossed 90 % too, and **the swap policy activated and
  selected a target, ahead of the kernel**: oomd marked one `rex.service/terminal-…` leaf in
  `app.slice` for killing, and nothing in `session.slice`. The kill itself is not
  corroborated in the field (§ Step 6 evidence, "Kills"). Completed kills by the same policy
  were shown in the step 5 VM runs (6/6). Across the next sample, `MemAvailable` rose about
  1.4 GiB but swap barely moved, and tmpfs holds a substantial part of swap (W3).
  Result, adora (collected 2026-12-08 through Rex, read-only; § Step 6 evidence): **passes,
  never tested.** It had no kernel OOM kill and no oomd entry from 2026-11-25 to
  2026-12-08. Swap peaked at 21 % and RAM at 46 %, so nothing should have acted.
- [x] **7. Archive:** `git mv` this plan into `docs/plans/done/` in the PR that closes #1752.
  (Superseded by W6, which does the same in the wrap-up PR.)

## Step 6 evidence (melog, collected 2026-12-08 19:15 CET)

Collected read-only, with no root. The field window was 2026-11-25 to 2026-12-02. Data up to
the time of collection is included, because the only kill came after the window.

**Machine state.** Booted image `26.08.202611262004` since 2026-11-29 09:00 (boot
`8aebd97a`). 31 GiB RAM, zswap on, one 15.6 GiB `/var/swap/swapfile`.
`systemctl --user show app.slice` gives `ManagedOOMSwap=kill` and
`ManagedOOMMemoryPressure=kill`. `oomctl` shows `Swap Used Limit: 90.00%` and lists only
users' `app.slice` (uids 0, 952 and 1000) as swap-monitored. Its `Swap Usage: 0B` per
monitored cgroup does not match the cgroup's real 15 GiB (see W4). The sampler
`krytis-swap-eval-sample.service` was active and had been restarted on 2026-12-05 19:41.
Its log shows no gap longer than 10 minutes.

**Kills.**
- `journalctl _TRANSPORT=kernel --since 2026-11-25 -g 'oom-kill:|invoked oom-killer'`
  returned no entries, across all four boots since 2026-11-25. On 2026-11-21 there were
  three kernel kills.
- `journalctl _COMM=systemd-oomd --since 2026-11-25` returned exactly one marking:

  ```
  2026-12-08T18:40:19 systemd-oomd[696]: Considered 79 cgroups for killing, top candidates were:
      Path: /user.slice/user-1000.slice/user@1000.service/app.slice/rex.service/terminal-01a2470a-5a0c-7ca5-9b5f-1d798149af54
          Swap Usage: 4.6G
  Marked …/app.slice/rex.service/terminal-01a2470a-… for killing due to memory used
  (30374068224) / total (33561563136) and swap used (16780357632) / total (16780357632)
  being more than 90.00%
  ```

  RAM was 90.5 % used and swap 100 %. The target was one leaf terminal cgroup. Nothing in
  `session.slice` was marked, and the rest of `rex.service` survived. In systemd 262.2,
  "Marked … for killing" is logged when oomd picks the target. Sending the kill is a
  separate step after it (`src/oom/oomd-util.c`, about L353–L370).

  **No corroboration of the kill was found:**
  - `journalctl --user` from 18:39:30 to 18:42 has no exit, `Consumed` or SIGKILL line for
    that terminal.
  - The Rex server's (`rex[4906]`) only non-routine lines are `websocket control ended
    unexpectedly` reconnects. Those also appear at 18:40:00, before the marking, and they
    don't name the terminal. The next terminal events are new blocks at 18:41:46.
  - The sampler TSV records no cgroup names, so it can't show the cgroup disappearing.
  - The cgroup was gone at 19:15, which fits a kill but also fits a normal exit.

  So the field result is **policy activation and target selection**, not a confirmed kill.
  Completed kills by this policy were shown in the step 5 VM runs. The journal doesn't
  record which program ran in that terminal.

**Sampler rows** (`~/.local/state/krytis/swap-eval/melog-20261125-9ccbdcb0.tsv`,
`-20261126-f696f3bb`, `-20261128-d49bc6c0`, `-20261128-220df8ad`, `-20261129-8aebd97a`).
"Swap ≥ 90" and "both ≥ 90" count 30 s rows. "Both" means RAM (total − `MemAvailable`) and
swap were each at 90 % or more.

| day | rows | swap ≥ 90 | both ≥ 90 | max swap | max RAM used | max PSI full avg10 | max `app.slice` full avg10 |
|---|---|---|---|---|---|---|---|
| 11-25 | 1959 | 0 | 0 | 16 % | 47 % | 4.31 | 0.26 |
| 11-26 | 2339 | 0 | 0 | 22 % | 60 % | 1.93 | 0.05 |
| 11-27 | 2620 | 0 | 0 | 41 % | 44 % | 3.70 | 0.08 |
| 11-28 | 333 | 0 | 0 | 0 % | 18 % | 0.00 | 0.00 |
| 11-29 | 1794 | 0 | 0 | 80 % | 72 % | 4.46 | 1.10 |
| 11-30 | 2875 | 0 | 0 | 74 % | 65 % | 4.44 | 0.64 |
| 12-01 | 2873 | 94 | 0 | 100 % | 77 % | 5.24 | 2.57 |
| 12-02 | 2874 | 414 | 0 | 100 % | 63 % | 6.49 | 1.11 |
| 12-03 | 2874 | 1783 | 0 | 100 % | 77 % | 5.58 | 4.32 |
| 12-04 | 2874 | 677 | 0 | 100 % | 74 % | 7.75 | 4.13 |
| 12-05 | 2873 | 1202 | 0 | 100 % | 85 % | 4.12 | 3.39 |
| 12-06 | 2873 | 2783 | 0 | 100 % | 83 % | 3.56 | 3.16 |
| 12-07 | 2874 | 1976 | 0 | 100 % | 65 % | 5.67 | 4.04 |
| 12-08 | 2301 | 2275 | 0 | 100 % | 84 % | 4.27 | 3.06 |

`mise run swap-eval summary` over the same five logs: 286.7 h on arm `zswap`, peak swap
15.6 GiB, PSI full stall 3.5 s/h, max `app.slice` full avg10 4.32, **0 of 34335 samples**
with `app.slice` full ≥ 50 %. Swap first reached 90 % on 2026-12-01 14:01:53. It has been
at 90 % or more continuously since 2026-12-08 14:39:57.

Two notes on the table. No 30 s row caught RAM at 90 %: the oomd marking came between the
18:40:03 row (84.4 %) and the 18:40:33 row, and oomd polls far more often than the sampler.
The pressure kill was never close: `app.slice` full avg10 peaked at 4.32 against a 50 % limit.

**Around the marking** (rows from `melog-20261129-8aebd97a.tsv`):

| time | `MemAvailable` | swap free | `app_swap_k` |
|---|---|---|---|
| 18:40:03 | 5,115,444 kB | 28 kB | 15,423,640 |
| 18:40:33 | 6,577,336 kB | 804 kB | 15,417,496 |

Between the two rows, each counter moved on its own:
- `MemAvailable`: +1,461,892 kB (about +1.4 GiB)
- global swap free: +776 kB
- `app.slice` swap charge: −6,144 kB (about −6 MiB)

oomd's candidate list had shown 4.6 GiB of swap for the target. None of these deltas can be
attributed to the target with certainty, because the kill isn't corroborated and other
processes were running.

**Where the swap is** (live at 19:15, after the marking):
- `/tmp` is the image's `tmp.mount` tmpfs, `size=16387484k` (half of RAM). It held 8.4 GiB:
  `/tmp/pr37-target` 4.2 GiB, a Rust target directory from 2026-12-05, plus
  `/tmp/claude-1000` 2.9 GiB and others. `/dev/shm` held another 0.4 GiB. `Shmem` in
  `/proc/meminfo` (resident tmpfs and shared memory) was only 0.5 GiB. So tmpfs file
  content is a **substantial contributor** to the 15.6 GiB of used swap, up to roughly
  8 GiB, less whatever was dropped rather than swapped.
- Killing a process doesn't free a tmpfs file. That is why a swap kill can relieve RAM
  without relieving swap while tmpfs holds swap.
- `rex.service`'s `memory.swap.current` was 10.8 GiB. The sum over its live direct
  children was 5.4 GiB. `cgroup.stat` reported `nr_dying_subsys_memory 32`. The difference
  is **not attributed** here: `memory.swap.current` is hierarchical, and the dying-cgroup
  count gives no bytes. Likewise, the target's 4.6 GiB is not attributed to tmpfs.
- The live leaves with the most swap were:
  - a Rex terminal: 3.0 GiB swap and 0.5 GiB RAM. It held only a `claude` process with
    41 MiB `VmSwap`, so most of its charge isn't process anonymous memory.
  - `bluefin-pilot-vm@node.service` (qemu): 1.5 GiB.
  - a Faugus/Wine game scope: 0.9 GiB.

**Reading against the success criteria.**
- *Something acts before the kernel when swap runs out*: **met for activation.** oomd's
  swap policy activated and selected a target, and the kernel OOM killer never ran. On
  2026-11-21 the same machine had three kernel kills. The field kill itself isn't
  corroborated. The step 5 VM runs showed completed kills (6/6).
- *The target stays inside `app.slice`, as one leaf, never the session* (rule 1): **met.**
- *No action on a desktop with RAM free* (the LP #1972159 concern): **met.** Swap was at
  90–100 % for most of 2026-12-01 to 12-08 with 15–35 % of RAM free, and oomd held off.
  PSI stayed low throughout (system full avg10 ≤ 7.75).
- *Acting relieves the shortage*: **not shown.** Across the marking, `MemAvailable` rose
  about 1.4 GiB, but global swap free rose only 776 KiB and `app.slice`'s swap charge
  fell only 6 MiB. tmpfs holds a substantial part of swap, and no kill frees it. So
  **repeated kills are possible** whenever RAM nears 90 % again. They weren't observed:
  there was one marking in 14 days. That is about tmpfs sizing and use, not the oomd
  policy this issue chose, so it goes to a follow-up (W3).

## Step 6 evidence (adora, collected 2026-12-08 20:03 CET)

adora has no sshd (`ssh -o BatchMode=yes adora true` got `Connection refused`). The owner
approved collecting through its Rex server. A read-only script ran in an unfocused pane
(`rex -S rex-adora.<tailnet> run --wait --focus=false --shell=none`), and its output and
the sample logs were copied back with `rex cp`. The temp files were removed on both
machines, and the panes closed when the commands exited. No root was used.

**Machine state.**
- Image `26.08.202612022127`, booted 2026-12-04 12:04 (boot `1043f38a`). 31 GiB RAM, one
  15.5 GiB `/var/swap/swapfile`, zswap on.
- `app.slice`: `ManagedOOMSwap=kill`, `ManagedOOMMemoryPressure=kill`.
- `oomctl`: `Swap Used Limit: 90.00%`. Swap-monitored: only users' `app.slice` (uids
  60339 and 974). As on melog, it showed `Swap Usage: 0B` while that `app.slice`'s
  `memory.swap.current` was 1,502,609,408 bytes (1.4 GiB).
- At collection: 2.3 GiB of 15.5 GiB swap used, `MemAvailable` 21 GiB, `/tmp` 69 MiB,
  `Shmem` 0.27 GiB.
- The sampler `krytis-swap-eval-sample.service` was active.
- The user is in `wheel`. `journalctl` read the system journal: its boot list spans
  15 boots, and the kernel query walked every boot since 2026-11-25.

**Kills.** Both of these returned `-- No entries --` across the 10 boots since 2026-11-25:
- `journalctl _TRANSPORT=kernel --since 2026-11-25 -g 'oom-kill:|invoked oom-killer'`
- `journalctl _COMM=systemd-oomd --since 2026-11-25`

**Sampler rows.** There are 11 logs, `adora-20261125-c6a777d3.tsv` through
`adora-20261204-1043f38a.tsv`, covering every boot since 2026-11-25. Columns as in the
melog table:

| day | rows | swap ≥ 90 | both ≥ 90 | max swap | max RAM used | max PSI full avg10 | max `app.slice` full avg10 |
|---|---|---|---|---|---|---|---|
| 11-25 | 1111 | 0 | 0 | 0 % | 22 % | 0.00 | 0.00 |
| 11-26 | 1402 | 0 | 0 | 0 % | 11 % | 0.00 | 0.00 |
| 11-27 | 1996 | 0 | 0 | 0 % | 10 % | 0.00 | 0.00 |
| 11-28 | 2871 | 0 | 0 | 0 % | 5 % | 0.00 | 0.00 |
| 11-29 | 2870 | 0 | 0 | 0 % | 6 % | 0.00 | 0.00 |
| 11-30 | 1965 | 0 | 0 | 0 % | 20 % | 0.00 | 0.00 |
| 12-01 | 600 | 0 | 0 | 0 % | 23 % | 0.18 | 0.00 |
| 12-02 | 614 | 0 | 0 | 0 % | 13 % | 0.00 | 0.00 |
| 12-03 | 851 | 0 | 0 | 0 % | 20 % | 0.00 | 0.00 |
| 12-04 | 695 | 0 | 0 | 0 % | 12 % | 0.00 | 0.00 |
| 12-05 | 568 | 0 | 0 | 0 % | 12 % | 0.00 | 0.00 |
| 12-06 | 2871 | 0 | 0 | 4 % | 38 % | 7.61 | 7.85 |
| 12-07 | 2871 | 0 | 0 | 21 % | 46 % | 2.97 | 0.51 |
| 12-08 | 2399 | 0 | 0 | 16 % | 38 % | 0.00 | 0.00 |

In all, 23684 rows on arm `zswap`, with 0 rows where `app.slice` full avg10 was 50 % or
more. Days with fewer rows are days the laptop was suspended or off.

**Reading.** adora never came near either oomd limit. It confirms that the shipped config
is present, and that nothing acts on a lightly loaded laptop. It has no swap-exhaustion
data. The field data for exhaustion is melog's.

## Wrap-up (2026-12-08)

Recorded here rather than in a new dated plan. This plan is #1752's single record, and
step 6's evidence belongs next to the steps 0–5 evidence it completes. A second plan for
the same issue would split that record across two files in `docs/plans/done/`.

- [x] **W1. adora's evidence.** Collected through Rex on 2026-12-08, with the owner's
  approval. See § Step 6 evidence (adora). No kill of any kind, so nothing reopens the
  decision.
- [x] **W2. Post the step 6 result on #1752.** One comment combines melog's marking
  (activation, kill not corroborated), the counters, the tmpfs note and adora's result.
- [x] **W3. File the follow-up:** #1986 "Stop tmpfs pinning swap" (`effort:S`, with a
  sizing comment). The problem: `/tmp` is a tmpfs of half of RAM, and swap is also half of
  RAM, so `/tmp` alone can fill swap. On melog, tmpfs was a substantial contributor to full
  swap (up to about 8 GiB of 15.6). oomd's kills free no tmpfs pages, so repeated kills are
  possible while that swap stays used. None were observed. The options it carries:
  - (a) Cap `tmp.mount`, e.g. `size=25%`, with a drop-in in `config/`.
  - (b) Document in `swap-tuning.md` that build trees such as Cargo `target/` belong under
    `/var/tmp` or `~/.cache`, not `/tmp`.
  - (c) Have `swap-eval sample` record tmpfs `Shmem` and swapped tmpfs, so the logs show it.

  #1752 isn't widened to cover this. Its goal, "what acts when swap runs out", is met.
- [x] **W4. Skill updates:**
  - `docs/skills/desktop.md` § systemd-oomd: the field result, that "Marked … for
    killing" logs the selection and not a completed kill, the tmpfs, hierarchy and
    dying-cgroup caveats, and `oomctl`'s `0B`. The plan pointer now names the `done/`
    path.
  - `docs/skills/swap-tuning.md` § Measuring: the sampler can miss a short RAM peak, plus a
    pointer to #1986.
  - Grep for pointers to this plan: `git grep 2026-11-22-oomd-swap-exhaustion` and
    `gh issue list --state open --search 'oomd in:body'`.
- [x] **W5. Verify:** `mise run docs-links` passes. `mise run build-changed --dry-run`
  lists no BuildStream inputs: the PR touches `docs/` and one comment line in
  `mise/tasks/oomd-test` (the plan's new path). So the image gates don't apply.
- [x] **W6. Archive:** steps 6 and 7 are ticked, and this plan moved to `docs/plans/done/`
  in the PR that says `Closes #1752`. The owner merges it (Merge Gate).

**Decisions (owner, 2026-12-08):**
1. adora's evidence: collect it through Rex. Done.
2. Close #1752 on this evidence: activation and target selection in the field, plus
   completed kills in the VM.
3. File the tmpfs follow-up: #1986.

**Risks:**
- Only one field activation was seen. Its kill isn't corroborated, and the program in the
  target terminal is unknown. A second activation, with the unit's exit captured, would
  confirm the kill and show whether repeated kills happen.
- melog's swap is at 100 % now, so another activation is possible the next time RAM nears
  90 %. A VM run or a build in a Rex terminal is a prime candidate. That isn't a reason to
  hold #1752, but warn the owner before any heavy job.

## Non-goals

- `session.slice` and `user@.service` stay out of the candidate set (#1216's reasons).
- Tuning MGLRU `min_ttl_ms` is a kernel default, like `swappiness`. If step 0 shows it
  matters, file it separately.
