#!/usr/bin/env bash
# iso-secure-boot-files.sh <sealed-image> <out-dir> [--seal-live-uki]
#
# Gathers what a sealed live ISO boots through (#1822, part 4) into <out-dir>,
# for scripts/iso-sd-boot.sh's LIVE_UKI/SHIM_DIR, and checks the signatures:
#
#   shimx64.efi, mmx64.efi, krytis-db.cer  /usr/lib/krytis/secure-boot/ in the payload
#   grubx64.efi       the payload's Krytis-signed systemd-bootx64.efi (only the
#                     sealed image's copy is signed; the live container's isn't)
#   krytis-live.efi   the signed live UKI: the OCI referrer that publish.yml's
#                     `mise run seal-live-uki --attach` hung on the payload's
#                     registry digest, or, with --seal-live-uki, one signed here
#                     with the keys from `mise run pull-keys`
#
# Never falls back to an unsigned live boot: no referrer and no --seal-live-uki
# is an error naming both ways out (decision D1 in
# docs/plans/done/2026-12-02-shim-mok-4-live-iso.md).
#
# Signatures are checked with sbverify inside the payload image, against the
# payload's own certificate, before anything else reads the files: an edited
# UKI fails here, not in live/src/build-iso.sh's identity check.
#
# Run from the repo root (mise/tasks/build-iso does).
set -euo pipefail

IMAGE="${1:?usage: iso-secure-boot-files.sh <sealed-image> <out-dir> [--seal-live-uki]}"
OUT="${2:?usage: iso-secure-boot-files.sh <sealed-image> <out-dir> [--seal-live-uki]}"
SEAL_LOCALLY=$([[ "${3:-}" == "--seal-live-uki" ]] && echo 1 || echo 0)
REGISTRY="ghcr.io/starlit-os/krytis"
ARTIFACT_TYPE="application/vnd.starlit.krytis.live-uki.v1"
SB=/usr/lib/krytis/secure-boot

PAYLOAD_CONFIG="sha256:$(podman image inspect --format '{{.Id}}' "${IMAGE}")"
rm -rf "${OUT}"
mkdir -p "${OUT}"
OUT="$(realpath "${OUT}")"

echo "==> Copying shim, MokManager, the certificate and signed systemd-boot from ${IMAGE}..."
if ! podman run --rm "${IMAGE}" test -f "${SB}/shimx64.efi"; then
    echo "==> ERROR: ${IMAGE} has no ${SB}/shimx64.efi: it predates the shim chain (#1822)," >&2
    echo "    so a Secure Boot ISO can't be built around it. Use a newer sealed image." >&2
    exit 1
fi
CTR=$(podman create "${IMAGE}" true)
trap 'podman rm -f "${CTR}" >/dev/null 2>&1 || true' EXIT
for f in shimx64.efi mmx64.efi krytis-db.cer; do
    podman cp "${CTR}:${SB}/${f}" "${OUT}/${f}"
done
podman cp "${CTR}:/usr/lib/systemd/boot/efi/systemd-bootx64.efi" "${OUT}/grubx64.efi"
podman rm -f "${CTR}" >/dev/null

if [[ "${SEAL_LOCALLY}" -eq 1 ]]; then
    echo "==> --seal-live-uki: signing a live UKI for ${IMAGE} here..."
    ./mise/tasks/seal-live-uki --image "${IMAGE}" --output-dir "${OUT}"
    rm -f "${OUT}/krytis-live.json"
else
    # The referrer hangs on the manifest digest the image was pushed as, which a
    # pulled image records in RepoDigests. A local seal-uki image has none.
    mapfile -t REFS < <(podman image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "${IMAGE}" |
        grep "^${REGISTRY}@sha256:" || true)
    UKI_REF=""
    for ref in "${REFS[@]}"; do
        echo "==> Looking for the live UKI referrer of ${ref}..."
        UKI_REF=$(oras discover --format json --artifact-type "${ARTIFACT_TYPE}" "${ref}" |
            python3 -c '
import json, sys
config, registry = sys.argv[1:]
found = [r for r in json.load(sys.stdin).get("referrers") or []
         if r.get("annotations", {}).get("dev.starlit.krytis.live-uki.payload-config") == config]
# Newest first by creation time, digest as the tie-break, so reruns agree.
found.sort(key=lambda r: (r["annotations"].get("org.opencontainers.image.created", ""), r["digest"]))
if len(found) > 1:
    print("==> %d live UKIs for %s; using the newest, %s" % (len(found), config, found[-1]["digest"]), file=sys.stderr)
print(registry + "@" + found[-1]["digest"] if found else "")
' "${PAYLOAD_CONFIG}" "${REGISTRY}")
        [[ -n "${UKI_REF}" ]] && break
    done
    if [[ -z "${UKI_REF}" ]]; then
        echo "==> ERROR: no signed live UKI for ${IMAGE} (${PAYLOAD_CONFIG})." >&2
        if [[ ${#REFS[@]} -eq 0 ]]; then
            echo "    It was never pulled from ${REGISTRY}, so it has no published live UKI." >&2
        else
            echo "    None of ${REFS[*]} has a ${ARTIFACT_TYPE} referrer: it was published" >&2
            echo "    before publish.yml signed live UKIs." >&2
        fi
        echo "    Either sign one locally: mise run build-iso --sealed --seal-live-uki" >&2
        echo "    or name a published sealed image: mise run build-iso --sealed --payload-image ${REGISTRY}@<digest>" >&2
        exit 1
    fi
    echo "==> Pulling ${UKI_REF}..."
    oras pull --output "${OUT}" "${UKI_REF}"
fi
[[ -f "${OUT}/krytis-live.efi" ]] || { echo "==> ERROR: no krytis-live.efi in ${OUT}" >&2; exit 1; }

echo "==> Checking the signatures against ${IMAGE}'s ${SB}/krytis-db.cer..."
podman run --rm -v "${OUT}:/sb:ro" "${IMAGE}" sh -euc "
    openssl x509 -inform DER -in ${SB}/krytis-db.cer -out /tmp/db.pem
    sbverify --cert /tmp/db.pem /sb/grubx64.efi
    sbverify --cert /tmp/db.pem /sb/krytis-live.efi
    cmp ${SB}/krytis-db.cer /sb/krytis-db.cer"
echo "==> ${OUT}: shim chain and live UKI ready for ${PAYLOAD_CONFIG}"
