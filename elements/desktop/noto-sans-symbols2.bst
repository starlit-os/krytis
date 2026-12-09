# Noto Sans Symbols 2: symbol fallback for terminal UIs (#1950).
# Covers Miscellaneous Technical (U+23F4-23F7), Geometric Shapes
# (U+25B0/25B1) and arrows that DejaVu and Noto Color Emoji miss. Rex Rune
# serves script-less symbols only from a fixed family list that names
# "Noto Sans Symbols 2", without a fontconfig fallback there, so charset
# matching alone doesn't help it.
#
# Why not freedesktop-sdk.bst:components/noto-fonts.bst: it installs every
# hinted Noto family, and building it, even to copy one file out, clones
# notofonts.github.io (~1.5 GB) on every cold build (#1950).
#
# Update path: `mise run tarball-update noto-sans-symbols2`
# (github-release-family provider, track-tarball matrix).
kind: manual

sources:
- kind: zip
  url: github_files:notofonts/symbols/releases/download/NotoSansSymbols2-v2.008/NotoSansSymbols2-v2.008.zip
  # The zip has several top-level entries (NotoSansSymbols2/, OFL.txt, ...).
  base-dir: ""
  ref: 346c930bbe8eb946701a05c54e9c11a2094dee1d93c387bf1771c0a3e335688f

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ""
  # %{install-extra}'s default globs (COPYING*, COPYRIGHT*, [Cc]opyright*,
  # LICEN*, [Ll]icen*) don't match OFL.txt; fdsdk's noto-fonts.bst names its
  # licence the same way.
  license-files-extra: OFL.txt

config:
  strip-commands:
  - ":"
  install-commands:
  - |
    install -Dm644 NotoSansSymbols2/hinted/ttf/NotoSansSymbols2-Regular.ttf \
      "%{install-root}%{datadir}/fonts/noto-sans-symbols2/NotoSansSymbols2-Regular.ttf"
  - "%{install-extra}"
