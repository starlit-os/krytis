# eSIM profiles with lpac

krytis ships [lpac](https://github.com/estkme-group/lpac) (`elements/desktop/lpac.bst`, #1083), a
local profile assistant (LPA, GSMA SGP.22) CLI. It downloads, enables, disables and deletes eSIM
profiles on a WWAN module's eUICC. ModemManager then uses whichever profile is enabled.

> **Not yet verified on hardware (as of 2026-12-09).** The backend and ModemManager guidance
> below comes from lpac `v2.3.0`'s source and docs, not from a test session. The acceptance run
> on adora (ThinkPad T14) is step 6 of `docs/plans/2026-12-08-lpac-esim.md`. Replace this note
> with its results: modem model, backend, and what ModemManager needed.

## Which backend for which modem

lpac picks its APDU backend from `LPAC_APDU`. `lpac driver list` shows the compiled-in backends
(the `LPAC_APDU` array): krytis builds `pcsc`, `at`, `mbim` and `qmi`. Don't use
`lpac driver apdu list` for that: it asks the *selected* backend to enumerate its devices.

Find the modem's control port first: `mmcli -m 0` lists its ports (`cdc-wdm0 (mbim)` or
`cdc-wdm0 (qmi)`), its model and its primary port.

| Modem | Environment |
| --- | --- |
| MBIM (most Intel and Fibocom modules, Quectel in MBIM mode) | `LPAC_APDU=mbim LPAC_APDU_MBIM_USE_PROXY=1`, plus `LPAC_APDU_MBIM_DEVICE=/dev/cdc-wdmN` when the port isn't `/dev/cdc-wdm0` |
| QMI (Qualcomm and Sierra modules) | `LPAC_APDU=qmi LPAC_APDU_QMI_DEVICE=/dev/cdc-wdmN` |
| Serial fallback | `LPAC_APDU=at LPAC_APDU_AT_DEVICE=/dev/ttyUSBn`. ModemManager may already hold the tty |
| USB reader or removable eUICC card | `LPAC_APDU=pcsc` (default backend) |

`export` these variables in the shell, for example
`export LPAC_APDU=mbim LPAC_APDU_MBIM_USE_PROXY=1`, so that every later `lpac` command uses the
same backend and device. That includes the `notification` commands below. A bare `lpac` without
them falls back to `pcsc` and doesn't reach the modem.

`LPAC_APDU_MBIM_UIM_SLOT` and `LPAC_APDU_QMI_UIM_SLOT` pick the slot on dual-slot modules
(default 1). HTTP goes through libcurl (`LPAC_HTTP=curl`, the default).

## Coexisting with ModemManager

Leave ModemManager running and go through the proxies:

- **MBIM** reaches `mbim-proxy` only with `LPAC_APDU_MBIM_USE_PROXY=1`. Without it, lpac opens
  the device directly and fights ModemManager for it.
- **QMI** always goes through `qmi-proxy`: `v2.3.0`'s `driver/apdu/qmi.c` (lpac's tree) opens the
  device with `QMI_DEVICE_OPEN_FLAGS_PROXY` unconditionally. There is no setting for it.

Whether ModemManager picks up a newly enabled profile on its own, or needs
`mmcli -m 0 --inhibit` or a modem reset, is unverified (see the note at the top).

## Notifications

Every profile operation queues a notification on the eUICC for the carrier (SGP.22), and lpac
never sends them by itself. `profile delete` only queues one, and `notification process` keeps
the notification after sending it unless you pass `-r`. After every `download`, `enable`,
`disable` and `delete`:

```shell
lpac notification list
lpac notification process -a -r
```

Sending needs a working data connection. If it fails while switching profiles, retry once the
modem has registered again, and check that `notification list` ends up empty.

## Debugging

`LIBEUICC_DEBUG_APDU=1` and `LIBEUICC_DEBUG_HTTP=1` print the APDU and SM-DP+ traffic.

## `lpac version` prints `v0.0.0-unknown`

That's an upstream `v2.3.0` bug, not a broken package: `src/applet/version.c` includes
`version.h` and gets `src/applet/version.h` instead of the generated `src/version.h`, so
the git-describe string never reaches the binary. The element header has the details.
`lpac driver list` is the check that tells you which build you have.

## Updating lpac: the cJSON trap

`v2.3.0` vendors cJSON. Upstream `main` fetches it with CMake `FetchContent` instead, which
can't work in the BuildStream sandbox. The element passes `-DFETCHCONTENT_FULLY_DISCONNECTED=ON`
so the build never reaches for the network. When the track PR for the next release fails at
configure time, the element header comment says what to add.
