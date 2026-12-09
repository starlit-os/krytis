kind: cmake

# lpac: a local profile assistant (LPA, GSMA SGP.22) CLI for eSIM. It downloads, enables,
# disables and deletes profiles on a laptop WWAN module's eUICC, and sends the carrier
# notifications those operations queue. ModemManager only uses whichever profile is
# active, so without an LPA the image can't manage eSIM profiles at all (#1083).
#
# License: AGPL-3.0-only (src/, driver/, utils/). euicc/ is "LGPL-2.1-only OR
# LicenseRef-ESTKME-Commercial" and krytis takes the LGPL side; cjson/ is MIT (upstream's
# REUSE.toml; CMakeLists.txt's CPack line still says LGPL-2.0-only, which is stale).
# %{install-extra} ships every LICENSES/ file, including the commercial-license stub.
# The owner approved shipping it unmodified on 2026-12-08
# (https://github.com/starlit-os/krytis/issues/1083#issuecomment-7529073323).
#
# Backends (all four set explicitly, so an upstream default change can't drop one):
# - mbim: most Intel/Fibocom modules and Quectel in MBIM mode. Coexists with
#   ModemManager through mbim-proxy when LPAC_APDU_MBIM_USE_PROXY=1.
# - qmi: Qualcomm/Sierra modules. v2.3.0's driver/apdu/qmi.c always opens the device
#   with QMI_DEVICE_OPEN_FLAGS_PROXY, so it goes through qmi-proxy like ModemManager.
# - at: serial fallback (LPAC_APDU_AT_DEVICE). Already ON by default on UNIX in v2.3.0.
# - pcsc: USB card readers and removable eUICC cards.
# QMI_QRTR (Qualcomm SoCs, needs libqrtr) and GBINDER (libhybris) are left out.
# Usage: docs/skills/esim.md.
#
# cJSON: v2.3.0 vendors cjson/, so it builds offline. Upstream main fetches cJSON with
# FetchContent instead. FETCHCONTENT_FULLY_DISCONNECTED keeps the sandbox build off the
# network; on its own it doesn't guarantee a clear error (that needs CMake 3.30+ with
# CMP0170=NEW, and main declares 3.23). When a track PR brings in the FetchContent
# release, add -DCMAKE_POLICY_DEFAULT_CMP0170=NEW and either a second git_repo source
# for cJSON with FETCHCONTENT_SOURCE_DIR_CJSON pointed at it, or a desktop/cjson.bst.
#
# `lpac version` prints v0.0.0-unknown on v2.3.0, and git in build-depends doesn't help:
# src/applet/version.c's `#include "version.h"` resolves to src/applet/version.h (same
# directory first), which includes itself under #pragma once, so the generated
# src/version.h with the git-describe string is never read (checked 2026-12-09; git
# describe itself returns v2.3.0 in the sandbox). Upstream main has reworked that header
# since; recheck `lpac version` on the next bump before adding components/git.bst.
#
# CMAKE_SKIP_INSTALL_RPATH: the top-level CMakeLists.txt sets an install RPATH of
# %{libdir}/lpac for the optional shared libeuicc, which this static build never installs.

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-cmake.bst
- freedesktop-sdk.bst:components/pkg-config.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/curl.bst
- freedesktop-sdk.bst:components/pcsc-lite.bst
- freedesktop-sdk.bst:components/libmbim.bst
- freedesktop-sdk.bst:components/libqmi.bst

variables:
  cmake-local: >-
    -DLPAC_WITH_APDU_PCSC=ON
    -DLPAC_WITH_APDU_AT=ON
    -DLPAC_WITH_APDU_MBIM=ON
    -DLPAC_WITH_APDU_QMI=ON
    -DLPAC_WITH_HTTP_CURL=ON
    -DFETCHCONTENT_FULLY_DISCONNECTED=ON
    -DCMAKE_SKIP_INSTALL_RPATH=ON

sources:
- kind: git_repo
  url: github:estkme-group/lpac.git
  track: v*
  exclude:
  - '*rc*'
  - '*alpha*'
  - '*beta*'
  ref: v2.3.0-0-gc2fcf5e4b21c712d54e35a11da2ad9ad134fb821
