kind: stack

# Core bootable system — no desktop, no greeter.
# Desktop stack is layered on top (stacks/desktop.bst, added in B4/B5).
#
# Most of it is in stacks/base-initramfs.bst, which core/initramfs.bst stages too.
# The entries below are the ones the initrd never uses. Keeping them out of that
# stack means an update to one doesn't rebuild the initramfs (#2069).
depends:
  - stacks/base-initramfs.bst

  # ── Networking ─────────────────────────────────────────────────────
  - core/pangolin-cli.bst
  # Tailscale, shipped disabled; `mise tailscale:setup` opts a user in (#1384).
  - core/tailscale.bst
  - config/tailscale-setup.bst

  # ── Dev tooling ───────────────────────────────────────────
  - core/mise.bst
  - config/mise-aliases.bst
  - config/fido2-tasks.bst
