kind: manual

# The noctalia MX Control plugin (gamaraan/mx-control, #1220), from
# starlit-os/noctalia-plugins: the plugin's own repo plus the fixes krytis
# needs, merged there instead of carried here as patches. That repo's README
# lists them, and docs/design/carried-patches.md says when each can go.
#
# Installs to /usr/share/noctalia/plugins/mx-control. noctalia reads it there
# through the `krytis` path source in files/noctalia-skel/settings.toml. Path
# sources are loaded in place and never written to, so a read-only /usr is
# fine. That source is listed after `community`, and a later source wins for a
# duplicate plugin id, so this copy replaces the community one. The plugin is
# still not enabled by default: it only does anything with Logitech HID++
# hardware attached.
#
# The source has no tags, so this tracks main. The track matrix entry's
# `subdir: mx-control` opens a PR only when mx-control/ itself changed.
#
# Runtime: backend/run starts `python3 mxctl.py serve`, which imports Solaar.
# (Without a native Solaar it would use Solaar's Flatpak; krytis has the
# native one.)
depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/python3.bst
- desktop/solaar.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - |
    install -d "%{install-root}%{datadir}/noctalia/plugins"
    rm -r mx-control/tests mx-control/.gitignore
    cp -r mx-control "%{install-root}%{datadir}/noctalia/plugins/"
  - "%{install-extra}"

sources:
- kind: git_repo
  url: github:starlit-os/noctalia-plugins.git
  track: refs/heads/main
  ref: 24ddf7045218ab927181972b241ba9da194a4921
