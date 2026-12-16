# shellcheck shell=bash
# shellcheck disable=SC2034 # PCR_SECRET is consumed by seal-uki.
# The checkout pin enables signing. Never infer it from leftover local keys.
pcr_secret_args() {
    PCR_SECRET=()
    local pin=files/secure-boot/tpm2-pcr-public.pem
    [[ -e "$pin" ]] || return 0
    if ! openssl rsa -in files/boot-keys/pcr.key -passin pass: -pubout | cmp - "$pin"; then
        echo 'Missing RSA PCR key or key differs from the release pin' >&2
        return 1
    fi
    PCR_SECRET=(--secret "id=pcr_key,src=files/boot-keys/pcr.key")
}
