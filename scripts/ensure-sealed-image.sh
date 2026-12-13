#!/usr/bin/env bash
# ensure-sealed-image.sh — guarantee localhost/krytis:sealed exists and was
# sealed from the current inputs, re-running `mise run seal-uki` if not.
#
# Fresh means: :sealed's org.starlit-os.krytis.seal-inputs label equals
# seal_inputs (mise/lib/seal-inputs.sh) computed now, from the ID of
# localhost/krytis-input:latest (the Containerfile's FROM, which load-image
# tags), the SEAL_EPOCH seal-uki would resolve, the seal timestamp read from
# that image, and the certificates and seal files. seal-uki writes the label
# with the same function, so the two can't disagree. A missing label (a seal
# from before #1582) or a mismatch re-seals. Except under GITHUB_ACTIONS=true:
# there the seal step has just run, so an existing :sealed with a mismatching
# label is an error (something after the seal dropped it), not a reason to
# re-seal; a missing :sealed still seals.
#
# Not `Created`: seal-uki builds with `--timestamp` (#1582), which sets Created to
# the input's clock epoch, so it says nothing about when the seal ran. chunkify
# keeps the label, so a rechunked :sealed stays fresh. See
# docs/skills/secure-boot.md § Sealed-image freshness is a label, not `Created`.
#
# Callers: mise/tasks/push --sealed, mise/tasks/build-iso --sealed. Run from the
# repo root (it invokes ./mise/tasks/seal-uki and reads the seal inputs).
#
# With an image ref as $1, the freshness half is skipped and that image is only
# checked for being a genuine sealed build. Building an ISO around an image
# somebody else produced — the published one, for release validation — has no
# local inputs to compare against, and re-sealing would defeat the point.
set -euo pipefail

SEALED_TAG="${1:-localhost/krytis:sealed}"
INPUT_TAG="localhost/krytis-input:latest"
LABEL="org.starlit-os.krytis.seal-inputs"
EXPLICIT=$([[ -n "${1:-}" ]] && echo 1 || echo 0)

if [[ "${EXPLICIT}" -eq 1 ]]; then
    podman image exists "${SEALED_TAG}" || {
        echo "==> ERROR: ${SEALED_TAG} not found locally — pull it first" >&2
        exit 1
    }
elif ! podman image exists "${INPUT_TAG}"; then
    echo "==> ERROR: ${INPUT_TAG} not found locally — run mise build first (seal-uki seals it, and the freshness check compares against it)" >&2
    exit 1
fi

if [[ "${EXPLICIT}" -eq 0 ]]; then
    # shellcheck source=mise/lib/seal-inputs.sh
    source "$(dirname "${BASH_SOURCE[0]}")/../mise/lib/seal-inputs.sh"
    INPUT_ID=$(podman image inspect --format '{{.Id}}' "${INPUT_TAG}")
    # In a subshell: resolve_seal_epoch exits on failure, and SEAL_EPOCH must not
    # reach seal-uki below, which resolves it again (and refuses an inherited
    # value in CI). A failure here would fail seal-uki the same way.
    EPOCH=$(resolve_seal_epoch && echo "${SEAL_EPOCH}")
    TIMESTAMP=$(seal_timestamp "${INPUT_ID}")
    WANT=$(seal_inputs "${INPUT_ID}" "${EPOCH}" "${TIMESTAMP}")
    HAVE=""
    if podman image exists "${SEALED_TAG}"; then
        HAVE=$(podman image inspect --format "{{ index .Labels \"${LABEL}\" }}" "${SEALED_TAG}")
    fi

    # In CI the seal step has just run, so an existing :sealed whose label
    # doesn't match means something after it (chunkify, say) dropped or changed
    # the label. Re-sealing would silently push an unchunked image instead of
    # the rechunked one that was verified. A missing :sealed fails too: the seal
    # step should have made it, and sealing here would skip chunkify.
    if [[ "${HAVE}" != "${WANT}" && "${GITHUB_ACTIONS:-}" == "true" ]]; then
        if podman image exists "${SEALED_TAG}"; then
            echo "==> ERROR: ${SEALED_TAG} exists but its ${LABEL} ('${HAVE}') doesn't match the current inputs ('${WANT}') in CI (#1582)." >&2
            echo "    The seal step ran just before this, so a step after it (chunkify?) changed or dropped the label. Not re-sealing: that would push an unchunked image." >&2
        else
            echo "==> ERROR: ${SEALED_TAG} is missing in CI (#1582). The workflow's seal step should have built it; not sealing here, which would skip chunkify." >&2
        fi
        exit 1
    fi

    if [[ "${HAVE}" != "${WANT}" ]]; then
        echo "==> ${SEALED_TAG} is missing or wasn't sealed from the current inputs (${LABEL} '${HAVE}', want '${WANT}') — running mise run seal-uki..."
        ./mise/tasks/seal-uki
    fi

    if ! podman image exists "${SEALED_TAG}"; then
        echo "==> ERROR: ${SEALED_TAG} still missing after seal-uki" >&2
        exit 1
    fi
fi

# The tag existing is not proof it is sealed — a hand-tagged or half-built image
# would otherwise be pushed, or embedded in an ISO, as "the signed one" and only
# surface as a firmware rejection much later. The UKI is the one artifact only the
# sealed build produces. Same guard boot-test applies before an enforcing boot.
if ! podman run --rm "${SEALED_TAG}" sh -c '[ -f /boot/EFI/Linux/krytis.efi ]' 2>/dev/null; then
    echo "==> ERROR: ${SEALED_TAG} has no /boot/EFI/Linux/krytis.efi — that is not a sealed build." >&2
    echo "    Rebuild it:  mise run seal-uki" >&2
    exit 1
fi
