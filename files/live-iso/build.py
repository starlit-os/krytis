#!/usr/bin/env python3
"""Build the seed-and-migrate live ISO from the OCI image.

Ported from projectbluefin/dakota files/live-iso/build.py (#1940), in
sync with the commit in UPSTREAM; the Krytis changes are marked "Krytis".

usage: build.py IMAGE_LAYOUT OUTPUT_DIR [IMAGE_REFERENCE]

IMAGE_REFERENCE is where the installed system looks for updates. It
defaults to the reference recorded in the layout.

The ISO holds two partitions. The ESP boots the image's own kernel and
initramfs. The other is a btrfs seed filesystem laid out like a bootc
composefs install: the composefs repository plus the deployment's /etc and
/var. The live session mounts that seed with a zram device on top, and the
installer moves the running filesystem onto the target disk.

The seed is mounted read-only ("ro"): the medium can be write-protected or
a disc, and the early-boot sprout step is what makes the root writable.

Everything here works on plain files, without root, mounts or loop devices.

Environment:
  WORK               scratch directory on disk (default /build)
  ROOT_WORK          where the seed's tree is assembled (default /tmp)
  INSTALLER_TREE     the tree iso/installer.bst built
  SOURCE_DATE_EPOCH  the date written into the filesystems (default 0)
  REQUIRE_SEALED_UKI 1: fail unless the image carries a signed UKI (Krytis)
  SEED_ZSTD_LEVEL    compression of the seed (default 3). Level 15, the
                     highest mkfs.btrfs takes, makes the ISO about 0.3 GB
                     smaller and takes about eight minutes longer.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CFS = ["bootc", "internals", "cfs"]
VOLUME_ID = "KRYTIS-LIVE"  # Krytis (#1940)
# Fixed so the same input gives the same image.
SEED_UUID = "6d0e59c1-7e2f-4b0f-9b7e-64616b6f7461"
REPART_SEED = "5d1c1b06-5a44-4a0d-8d6f-64616b6f7461"
# Units that must not run in the live session: updaters, first-boot jobs, and
# everything that writes to the ESP. The medium can be read-only, and a
# failing /boot automount takes down every service sandboxed against it.
# The swap file would be written into memory (the live filesystem's writable
# device is zram), and btrfs cannot remove a device that holds an active one.
LIVE_MASKS = [
    "bluefin-swapfile-init.service", "var-swap-swapfile.swap",
    "flatpak-preinstall.service", "dakota-secure-boot-update.service",
    "bluefin-remove-installer.service", "ublue-booted-image.service",
    "uupd.timer", "bootc-fetch-apply-updates.timer", "boot.automount",
    "efi.automount", "systemd-boot-random-seed.service",
    "systemd-boot-update.service",
    # Krytis (#1823): first-boot jobs, the Secure Boot updaters, the swap
    # file and the updaters.
    "krytis-firstboot.service", "krytis-secure-boot-update.service",
    "krytis-swapfile-init.service",
    # Krytis (#510): in the live session zram0 is the root's writable device
    # (sprout), and the image's zram-generator.conf would claim it as swap.
    "systemd-zram-setup@zram0.service", "dev-zram0.swap",
    "secure-boot-enroll.service",
    "systemd-homed-firstboot.service", "systemd-cryptenroll-firstboot.service",
    "starlit-update.timer", "podman-auto-update.timer",
]
# Firmware that boots the ESP from an optical disc can fail when it is larger
# than 256 MiB (GNOME OS holds its ISO to 240 MiB for the same reason).
ESP_MAX_MB = 256
EFI_NAMES = {"x86_64": ("x64", "BOOTX64.EFI"), "aarch64": ("aa64", "BOOTAA64.EFI")}
# What to take out of the image: the state that becomes the deployment, and
# the boot files for the ESP.
IMAGE_PATHS = [
    "/etc", "/var", "/usr/lib/modules/*/vmlinuz",
    "/usr/lib/modules/*/initramfs.img",
    "/usr/lib/modules/*/kernel/drivers/block/zram/zram.ko*",
    # Krytis (#1823): CachyOS builds zram's compressors as modules.
    "/usr/lib/modules/*/kernel/lib/lz4/lz4hc_compress.ko*",
    "/usr/lib/modules/*/kernel/lib/842/842_compress.ko*",
    "/usr/lib/modules/*/kernel/lib/842/842_decompress.ko*",
    "/usr/lib/systemd/boot/efi/systemd-boot*.efi*", "/usr/lib/bootc/kargs.d",
    "/usr/lib/os-release",
    # Krytis (#1943): shim and MokManager, for an ISO that boots a signed live UKI.
    "/usr/lib/krytis/secure-boot",
    # Krytis (#1947): live_hook() takes these for a start from an optical disc.
    "/usr/bin/systemd-dissect", "/usr/lib/systemd/system/systemd-loop@.service",
]
# Krytis (#1943): where a signed live UKI goes on the ISO's ESP. systemd-boot finds
# it there by itself (a Type #2 entry); the installer deletes it from the target.
LIVE_UKI_PATH = "EFI/Linux/krytis-live.efi"
# The certificate MokManager's "Enroll key from disk" offers, named for
# the person who has to pick it there.
ENROLL_CERT_NAME = "Enroll Krytis Secure Boot key.cer"
REFERENCE = re.compile(r"[^/]+/.+:.+")
# A system account (below 1000) with SystemAccount=true in AccountsService:
# GDM then still offers initial setup when the live user logs out.
LIVE_ACCOUNT = {
    "passwd": "live:x:900:900:Krytis Live:/home/live:/bin/bash",
    "group": "live:x:900:",
    "shadow": "live::20000:0:99999:7:::",
    "gshadow": "live:!::",
}


class BuildFailed(Exception):
    """The ISO cannot be built. The message says why."""


def step(title: str) -> None:
    print(f"== {title}", flush=True)


def run(command: list, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run([str(part) for part in command], check=True, **kwargs)


def tool(name: str, *arguments) -> None:
    """Run one of the helpers that sit next to this file."""
    run([sys.executable, TOOLS / name, *arguments])


# -- pure helpers --------------------------------------------------------

def layout_reference(index: dict) -> str:
    """The reference an OCI layout records for its image."""
    try:
        return index["manifests"][0]["annotations"]["org.opencontainers.image.ref.name"]
    except (KeyError, IndexError):
        return ""


def boot_image(pull_output: str) -> str:
    """The image id `cfs oci pull --bootable` reports as the boot image."""
    found = re.search(r"^Boot image: (\S+)$", pull_output, re.MULTILINE)
    if not found:
        raise BuildFailed("the composefs pull did not report a boot image")
    return found.group(1)


def origin_file(reference: str, boot_digest: str, manifest: str, boot_type: str = "bls") -> str:
    """The deployment's .origin file, as bootc writes it."""
    return (
        "[origin]\n"
        f"container-image-reference = ostree-unverified-image:docker://{reference}\n"
        "\n[boot]\n"
        f"boot_type = {boot_type}\n"
        f"digest = {boot_digest}\n"
        "\n[image]\n"
        f"manifest_digest = {manifest}\n"
    )


def pe_sections(data: bytes) -> dict[str, bytes]:
    """The sections of a PE file such as a UKI, by name."""
    header = int.from_bytes(data[0x3C:0x40], "little")
    count = int.from_bytes(data[header + 6:header + 8], "little")
    optional = int.from_bytes(data[header + 20:header + 22], "little")
    table = header + 24 + optional
    sections = {}
    for index in range(count):
        entry = data[table + 40 * index:table + 40 * index + 40]
        name = entry[:8].rstrip(b"\0").decode()
        virtual, raw, pointer = (int.from_bytes(entry[o:o + 4], "little") for o in (8, 16, 20))
        sections[name] = data[pointer:pointer + min(virtual, raw)]
    return sections


def sealed_uki(dump: Path) -> tuple[str, str] | None:
    """Krytis (#1823 step 6): the signed UKI a sealed image carries in
    /boot/EFI/Linux, as (path, object), or None for an unsealed image."""
    found = []
    with dump.open("rb") as handle:
        for line in handle:
            fields = line.rstrip(b"\n").split(b" ")
            if len(fields) < 11 or not re.fullmatch(rb"/boot/EFI/Linux/[^/]+\.efi", fields[0]):
                continue
            if fields[8] in (b"", b"-") or not stat.S_ISREG(int(fields[2].lstrip(b"@"), 8)):
                raise BuildFailed(f"{fields[0].decode()} is not an external regular file")
            found.append((fields[0].decode(), fields[8].decode()))
    if len(found) > 1:
        raise BuildFailed(f"more than one UKI in /boot/EFI/Linux: {found}")
    return found[0] if found else None


def kernel_arguments(directory: Path, architecture: str) -> list[str]:
    """The kernel arguments the image asks for in /usr/lib/bootc/kargs.d."""
    arguments: list[str] = []
    if not directory.is_dir():
        return arguments
    for path in sorted(directory.glob("*.toml")):
        with path.open("rb") as handle:
            settings = tomllib.load(handle)
        wanted = settings.get("match-architectures")
        if wanted and architecture not in wanted:
            continue
        arguments += settings.get("kargs", [])
    return arguments


def os_release(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        key, separator, value = line.strip().partition("=")
        if separator:
            values[key] = value.strip("\"'")
    return values


def live_options(image_id: str, arguments: list[str]) -> str:
    """The live session's kernel command line: the loader entry's options, and the
    signed live UKI's .cmdline (#1943, files/live-iso/live-uki-parts.py).

    The composefs digest is optional ("?"): the seed has no fs-verity, the
    installer turns it on.
    """
    masks = "".join(f" systemd.mask={unit}" for unit in LIVE_MASKS)
    return (f"root=LABEL=dakota-live rootfstype=btrfs ro dakota.live{masks}"
            f" systemd.firstboot=no {' '.join(arguments)} composefs.digest=?v1-sha512-12:{image_id}")


def loader_entry(name: str, version: str, bootdir: str, image_id: str, arguments: list[str]) -> str:
    """The one boot entry of the ISO, when it has no signed live UKI."""
    return (
        f"title {name} Live\n"
        f"version {version}\n"
        f"linux /{bootdir}/vmlinuz\n"
        f"initrd /{bootdir}/initrd\n"
        f"initrd /{bootdir}/live.cpio\n"
        f"options {live_options(image_id, arguments)}\n"
    )


def live_hook(kernel: Path, image: Path, work: Path, out: Path) -> None:
    """The extra initramfs that makes the live root writable: Dakota's sprout hook
    and zram with its compressor modules, from the kernel's module tree `kernel`.

    On an optical disc the kernel can't read the partition table, and the
    partitions appear through systemd's own systemd-loop@.service, which udev
    starts. Krytis (#1947): the image's initramfs has the udev rule but not the
    unit or its program (dracut has them only in its systemd-import module), so
    they come along from the image root `image`."""
    hook = work / "hook"
    units = hook / "usr/lib/systemd/system"
    wants = units / "initrd-root-fs.target.wants"
    (hook / "usr/lib/dakota-live").mkdir(parents=True, exist_ok=True)
    wants.mkdir(parents=True, exist_ok=True)
    shutil.copy(TOOLS / "initrd/sprout", hook / "usr/lib/dakota-live")
    for module in sorted((kernel / "kernel/drivers/block/zram").glob("zram.ko*")):
        shutil.copy(module, hook / "usr/lib/dakota-live")
    # Krytis (#1823): zram's dependencies, loaded first by sprout.
    for pattern in ("kernel/lib/lz4/lz4hc_compress.ko*", "kernel/lib/842/842_*compress.ko*"):
        for module in sorted(kernel.glob(pattern)):
            shutil.copy(module, hook / "usr/lib/dakota-live" / ("dep-" + module.name))
    for unit in sorted((TOOLS / "initrd").glob("*.service")):
        shutil.copy(unit, units)
    # Krytis (#1947): copied without a fallback, so an image without them fails here.
    (hook / "usr/bin").mkdir(parents=True, exist_ok=True)
    shutil.copy(image / "usr/bin/systemd-dissect", hook / "usr/bin")
    (hook / "usr/bin/systemd-dissect").chmod(0o755)
    shutil.copy(image / "usr/lib/systemd/system/systemd-loop@.service", units)
    (wants / "dakota-live-sprout.service").symlink_to("../dakota-live-sprout.service")
    tool("mkcpio.py", hook, out)


def esp_megabytes(content_kb: int) -> int:
    """ESP size for the content: room for the FAT tables, rounded to 8 MiB."""
    return (content_kb // 1024 + 1 + 6 + 7) // 8 * 8


def apparent_kb(root: Path) -> int:
    """What `du -sk --apparent-size` reports: the sizes of the regular files
    and symbolic links below root, hard links once, rounded up to KiB."""
    seen = set()
    total = 0
    for directory, names, files in os.walk(root):
        for name in names + files:
            status = os.lstat(os.path.join(directory, name))
            if not (stat.S_ISREG(status.st_mode) or stat.S_ISLNK(status.st_mode)):
                continue
            if status.st_nlink > 1:
                if (status.st_dev, status.st_ino) in seen:
                    continue
                seen.add((status.st_dev, status.st_ino))
            total += status.st_size
    return -(-total // 1024)


def with_wheel_member(group: str, user: str) -> str:
    """The group file with `user` added to wheel."""
    lines = []
    for line in group.splitlines():
        fields = line.split(":")
        if fields[0] == "wheel" and len(fields) == 4:
            members = [member for member in fields[3].split(",") if member]
            if user not in members:
                fields[3] = ",".join(members + [user])
            line = ":".join(fields)
        lines.append(line)
    return "\n".join(lines) + "\n"


def with_automatic_login(config: str, user: str) -> str:
    """GDM's custom.conf with automatic login for `user`."""
    if re.search(r"^AutomaticLogin=", config, re.MULTILINE):
        return config
    if not re.search(r"^\[daemon\]$", config, re.MULTILINE):
        config = "[daemon]\n" + config
    return re.sub(r"^\[daemon\]$", f"[daemon]\nAutomaticLoginEnable=True\nAutomaticLogin={user}",
                  config, count=1, flags=re.MULTILINE)


# -- files ---------------------------------------------------------------

def rewrite(path: Path, change) -> None:
    """Replace a file's text with change(text), keeping its mode.

    Some of these files are read-only or mode 000, and the build sandbox may
    lack the capability to write to them regardless.
    """
    mode = path.stat().st_mode & 0o7777
    path.chmod(mode | 0o600)
    path.write_text(change(path.read_text()))
    path.chmod(mode)


def overlay(source: Path, target: Path) -> None:
    """Copy the tree `source` over `target`, as `cp -a source/. target/`."""
    target.mkdir(parents=True, exist_ok=True)
    for entry in sorted(source.iterdir()):
        destination = target / entry.name
        if entry.is_dir() and not entry.is_symlink():
            overlay(entry, destination)
            continue
        if destination.is_symlink() or destination.exists():
            destination.unlink()
        if entry.is_symlink():
            destination.symlink_to(os.readlink(entry))
        else:
            shutil.copy2(entry, destination)
    shutil.copystat(source, target)


def sha256_of(*paths: Path) -> str:
    """The SHA-256 of the files' contents, one after the other."""
    digest = hashlib.sha256()
    for path in paths:
        with path.open("rb") as handle:
            while chunk := handle.read(1 << 20):
                digest.update(chunk)
    return digest.hexdigest()


def set_times(root: Path, epoch: int) -> None:
    """Give everything below root, and root, the same timestamp."""
    for directory, names, files in os.walk(root):
        for name in names + files:
            os.utime(os.path.join(directory, name), (epoch, epoch), follow_symlinks=False)
    os.utime(root, (epoch, epoch))


def make_readable(*roots: Path) -> None:
    """A sandbox without CAP_DAC_OVERRIDE cannot read mode 000 files such as
    /etc/shadow, and mkfs.btrfs has to. They stay root-only."""
    for root in roots:
        for directory, _, files in os.walk(root):
            for name in files:
                path = Path(directory, name)
                if path.is_symlink() or os.access(path, os.R_OK):
                    continue
                path.chmod((path.stat().st_mode & 0o7777) | 0o600)
                print(f"made owner-readable: {path}")


def live_session(etc: Path, var: Path, tree: Path) -> None:
    """Turn the image's /etc and /var into a live session.

    Lays down the tree that iso/installer.bst built (the installer, its
    service and the live user's settings) and adds the live user with
    automatic login. Everything here is live-session state, and cleanup.py
    removes it once the system is installed: the paths in the tree's
    cleanup-paths, the account and the automatic login.
    """
    overlay(tree / "etc", etc)
    overlay(tree / "var", var)
    for name, entry in LIVE_ACCOUNT.items():
        path = etc / name
        if not path.exists():
            if name == "gshadow":
                continue
            raise BuildFailed(f"the image has no /etc/{name}")
        rewrite(path, lambda text, entry=entry: text if re.search(r"^live:", text, re.MULTILINE)
                else text + entry + "\n")
    rewrite(etc / "group", lambda text: with_wheel_member(text, "live"))
    # Krytis (#1823): greetd, not GDM. initial_session runs once per boot.
    greetd = etc / "greetd/config.toml"
    if greetd.exists():
        rewrite(greetd, lambda text: text if "[initial_session]" in text else
                text + '\n[initial_session]\ncommand = "start-umbriel"\nuser = "live"\n')
    gdm = etc / "gdm/custom.conf"
    gdm.parent.mkdir(parents=True, exist_ok=True)
    if not gdm.exists():
        gdm.write_text("[daemon]\n")
    rewrite(gdm, lambda text: with_automatic_login(text, "live"))


# -- the build -----------------------------------------------------------

def build(image: Path, out: Path, reference: str) -> None:
    # Krytis (#1941): mkfs.btrfs --rootdir records each file's owner, so the
    # build must run as root, as it does in a BuildStream sandbox. `bst shell`
    # runs as the calling user; `mise run build-live-iso` adds a root-mapped
    # user namespace. Built as uid 1000, the installed /etc belonged to uid 1000.
    if os.geteuid() != 0:
        raise BuildFailed("build.py must run as root (or in `unshare --map-root-user`): "
                          "the seed records file owners")
    work = Path(os.environ.get("WORK", "/build"))
    # The composefs importer writes objects through O_TMPFILE, which the
    # BuildStream sandbox's FUSE root does not support and its tmpfs /tmp
    # does. So the tree that becomes the seed lives in memory until
    # mkfs.btrfs has packed it, and needs about the size of the image in RAM.
    root = Path(os.environ.get("ROOT_WORK", "/tmp")) / "dakota-live-root"
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    installer_tree = Path(os.environ.get("INSTALLER_TREE", "/usr/share/dakota-live-installer"))
    extracted = work / "x"
    esp = work / "esp"
    for directory in (root, extracted, esp, out):
        directory.mkdir(parents=True, exist_ok=True)

    step("image layout")
    # The layout as given: fix-layout.py may rewrite the config, and a signed live
    # UKI names the original's config digest (#1943).
    source_image = image
    tool("fix-layout.py", image, work / "image")
    image = work / "image"
    if not reference:
        reference = layout_reference(json.loads((image / "index.json").read_text()))
    if not REFERENCE.fullmatch(reference):
        raise BuildFailed(f"{reference!r} is not a registry reference; pass IMAGE_REFERENCE")
    print(f"updates come from: {reference}")

    step("composefs repository (no fs-verity; the installer enables it)")
    repository = root / "composefs"
    cfs = [*CFS, "--repo", repository]
    run([*cfs, "init", "--insecure"])
    pulled = run([*cfs, "oci", "pull", "--bootable", f"oci:{image}", "dakota:live"],
                 stdout=subprocess.PIPE, text=True).stdout
    print(pulled, end="")
    # The repository can hold the same image in more than one EROFS format;
    # the one the kernel command line names is the boot image.
    image_id = boot_image(pulled)
    if not (repository / "images" / image_id).exists():
        raise BuildFailed("boot image not found in the repository")
    listing = run([*cfs, "oci", "images", "--json"], stdout=subprocess.PIPE, text=True).stdout
    manifest = json.loads(listing)["images"][0]["manifest_digest"]
    print(f"image id: {image_id}")

    step("files taken from the image")
    dump = work / "dump"
    with dump.open("wb") as handle:
        run([*cfs, "oci", "dump", "dakota:live"], stdout=handle)
    tool("extract.py", dump, repository / "objects", extracted, *IMAGE_PATHS)
    # Present only in images built with Secure Boot signing.
    signed = subprocess.run(
        [sys.executable, str(TOOLS / "extract.py"), str(dump), str(repository / "objects"),
         str(extracted), "/usr/lib/dakota/secure-boot"], stderr=subprocess.DEVNULL).returncode == 0
    if not signed:
        print("image is not signed for Secure Boot")
    kernels = sorted((extracted / "usr/lib/modules").iterdir())
    if len(kernels) != 1:
        raise BuildFailed(f"expected one kernel in the image, found {len(kernels)}")
    kernel = kernels[0]
    vmlinuz, initrd = kernel / "vmlinuz", kernel / "initramfs.img"

    step("deployment state")
    deploy = root / "state/deploy" / image_id
    var = root / "state/os/default/var"
    for directory in (deploy, var.parent, root / "boot"):
        directory.mkdir(parents=True, exist_ok=True)
    shutil.move(extracted / "etc", deploy / "etc")
    shutil.move(extracted / "var", var)
    (deploy / "var").symlink_to("../../os/default/var")
    uki = sealed_uki(dump)
    if not uki and os.environ.get("REQUIRE_SEALED_UKI") == "1":
        # Krytis (#1940): an image meant to be sealed must carry its signed
        # UKI, or the ISO would install a kernel/initrd entry instead.
        raise BuildFailed("REQUIRE_SEALED_UKI=1, but the image has no /boot/EFI/Linux/*.efi")
    if uki:
        # The installer copies this object to the ESP as the deployment's UKI.
        # Its command line must name the boot image, or it cannot boot the seed.
        sections = pe_sections((repository / "objects" / uki[1]).read_bytes())
        cmdline = sections[".cmdline"].decode()
        if f"composefs.digest=v1-sha512-12:{image_id}" not in cmdline.split():
            raise BuildFailed(f"{uki[0]} names another composefs image: {cmdline}")
        boot_digest = hashlib.sha256(sections[".linux"] + sections[".initrd"]).hexdigest()
        # Only the deployment UKI can authorize root unlock. Pass the public
        # key to the live installer separately from the live stub's /run.
        if sections.get(".pcrsig") and sections.get(".pcrpkey"):
            (deploy / "etc/krytis-payload-pcr.json").write_bytes(sections[".pcrsig"])
            (deploy / "etc/krytis-payload-pcr.pem").write_bytes(sections[".pcrpkey"])
        (root / "dakota-sealed-uki").write_text(uki[1] + "\n")
        print(f"sealed: {uki[0]} (object {uki[1]})")
        (deploy / f"{image_id}.origin").write_text(
            origin_file(reference, boot_digest, manifest, "uki"))
    else:
        (deploy / f"{image_id}.origin").write_text(
            origin_file(reference, sha256_of(vmlinuz, initrd), manifest))
    repository.chmod(0o700)
    make_readable(deploy / "etc", var)

    step("live session and installer")
    live_session(deploy / "etc", var, installer_tree)

    step("seed filesystem")
    set_times(root, epoch)
    size_kb = apparent_kb(root)
    seed = work / "seed.btrfs"
    with seed.open("wb") as handle:
        handle.truncate((size_kb + size_kb // 5 + 524288) * 1024)
    # With SOURCE_DATE_EPOCH and DETERMINISTIC_SEED mkfs.btrfs (7.3 and later)
    # writes the same filesystem for the same tree: sorted walk, fixed times
    # and UUIDs derived from the filesystem UUID.
    run(["mkfs.btrfs", "-L", "dakota-live", "-U", SEED_UUID,
         "--compress", f"zstd:{os.environ.get('SEED_ZSTD_LEVEL', '3')}",
         "--rootdir", root, "--shrink", seed],
        env={**os.environ, "DETERMINISTIC_SEED": "1", "SOURCE_DATE_EPOCH": str(epoch)})
    tool("check-seed.py", seed)
    run(["btrfstune", "-S", "1", seed])
    shutil.rmtree(root)

    step("ESP")
    machine = platform.machine()
    if machine not in EFI_NAMES:
        raise BuildFailed(f"no boot loader name known for {machine}")
    efi, boot_name = EFI_NAMES[machine]
    live_uki = os.environ.get("LIVE_UKI", "")
    loader = extracted / f"usr/lib/systemd/boot/efi/systemd-boot{efi}.efi"
    if live_uki:
        # Krytis (#1943): shim -> Krytis-signed systemd-boot -> the signed live UKI.
        # The sealed image's systemd-boot is
        # signed in place; shim starts it as grub<arch>.efi.
        secure_boot = extracted / "usr/lib/krytis/secure-boot"
        if not (secure_boot / f"shim{efi}.efi").exists():
            raise BuildFailed("LIVE_UKI is set, but the image has no shim in /usr/lib/krytis/secure-boot")
        # The UKI must be signed by the key the image's systemd-boot trusts: the
        # db certificate the image carries (LIVE_UKI_CERT overrides it, for tests
        # signed with a throwaway key; Codacy on #1997).
        cert = Path(os.environ.get("LIVE_UKI_CERT", "") or secure_boot / "krytis-db.cer")
        der = cert.read_bytes()
        if not der.startswith(b"-----BEGIN"):
            body = base64.encodebytes(der).decode()
            der = f"-----BEGIN CERTIFICATE-----\n{body}-----END CERTIFICATE-----\n".encode()
        pem = work / "live-uki-cert.pem"
        pem.write_bytes(der)
        for path in (Path(live_uki), pem):
            if not path.is_file() or path.is_symlink():
                raise BuildFailed(f"{path} isn't a regular file")
        sbverify = shutil.which("sbverify")
        if not sbverify:
            raise BuildFailed("sbverify not found: iso/tools.bst carries it (sbsigntools)")
        if subprocess.run([sbverify, "--cert", pem, live_uki],
                          stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT).returncode != 0:
            raise BuildFailed(f"{live_uki} isn't signed by {cert}")
        sections = pe_sections(Path(live_uki).read_bytes())
        if ".pcrsig" in sections:
            raise BuildFailed("Live UKI must not carry a root unlock signature")
        # The UKI was signed for this very image: its .krytis section names the
        # image's config digest (Codacy on #1997), as the referrer lookup did.
        signed_for = dict(line.split("=", 1) for line in
                          sections.get(".krytis", b"").decode().splitlines() if "=" in line)
        index = json.loads((source_image / "index.json").read_text())
        image_manifest = json.loads((source_image / "blobs/sha256" /
                                     index["manifests"][0]["digest"].split(":", 1)[1]).read_text())
        if signed_for.get("payload_config") != image_manifest["config"]["digest"]:
            raise BuildFailed(f"{live_uki} was signed for {signed_for.get('payload_config')}, "
                              f"not this image's {image_manifest['config']['digest']}")
        # The whole signed command line must be the one this seed's unsigned entry
        # would get: same root, masks, kargs and boot image (Codacy on #1997).
        cmdline = " ".join(sections.get(".cmdline", b"").decode().split())
        expected = " ".join(live_options(
            image_id, kernel_arguments(extracted / "usr/lib/bootc/kargs.d", machine)).split())
        if cmdline != expected:
            raise BuildFailed(f"{live_uki} isn't the live UKI for this seed.\n"
                              f"  signed:   {cmdline}\n  expected: {expected}")
        (esp / "EFI/BOOT").mkdir(parents=True, exist_ok=True)
        (esp / LIVE_UKI_PATH).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(secure_boot / f"shim{efi}.efi", esp / "EFI/BOOT" / boot_name)
        shutil.copy(secure_boot / f"mm{efi}.efi", esp / "EFI/BOOT" / f"mm{efi}.efi")
        shutil.copy(loader, esp / "EFI/BOOT" / f"grub{efi}.efi")
        shutil.copy(live_uki, esp / LIVE_UKI_PATH)
        # A machine with only Microsoft's keys: shim can't verify systemd-boot and
        # starts MokManager, whose "Enroll key from disk" finds this file. The
        # installer deletes it.
        shutil.copy(secure_boot / "krytis-db.cer", esp / ENROLL_CERT_NAME)
        (esp / "loader").mkdir(parents=True, exist_ok=True)
    else:
        # Krytis (#2253): named by the kernel and initrd, as bootc does since
        # 1.17.7. HP G10 firmware hangs on the 163-character kernel path that the
        # image id gave (bootc-dev/bootc#2585). The installed system keeps the name.
        bootdir = f"EFI/Linux/bootc_composefs-{sha256_of(vmlinuz, initrd)}"
        for directory in (esp / "EFI/BOOT", esp / bootdir, esp / "loader/entries"):
            directory.mkdir(parents=True, exist_ok=True)
        signed_loader = loader.with_name(loader.name + ".signed")
        secure_boot = extracted / "usr/lib/dakota/secure-boot"
        if (secure_boot / f"shim{efi}.efi").exists() and signed_loader.exists():
            # Shim starts the loader under the name it was built with.
            shutil.copy(secure_boot / f"shim{efi}.efi", esp / "EFI/BOOT" / boot_name)
            shutil.copy(secure_boot / f"mm{efi}.efi", esp / "EFI/BOOT" / f"mm{efi}.efi")
            shutil.copy(signed_loader, esp / "EFI/BOOT" / f"grub{efi}.efi")
            shutil.copy(secure_boot / "dakota-secure-boot.der", esp / "Enroll Dakota Secure Boot key.cer")
        else:
            shutil.copy(loader, esp / "EFI/BOOT" / boot_name)
        shutil.copy(vmlinuz, esp / bootdir / "vmlinuz")
        shutil.copy(initrd, esp / bootdir / "initrd")
        live_hook(kernel, extracted, work, esp / bootdir / "live.cpio")
        release = os_release(extracted / "usr/lib/os-release")
        (esp / "loader/entries/dakota-live.conf").write_text(loader_entry(
            release.get("NAME", "Krytis"), release.get("VERSION_ID", "0"), bootdir, image_id,
            kernel_arguments(extracted / "usr/lib/bootc/kargs.d", machine)))
    (esp / "loader/loader.conf").write_text("timeout 3\n")
    set_times(esp, epoch)

    step("disk image")
    esp_mb = esp_megabytes(apparent_kb(esp))
    if esp_mb > ESP_MAX_MB:
        largest = max((p for p in esp.rglob("*") if p.is_file()), key=lambda p: p.stat().st_size)
        raise BuildFailed(
            f"The boot files need a {esp_mb} MiB ESP, more than the {ESP_MAX_MB} MiB that boots "
            f"from optical media. The largest is {largest.relative_to(esp)}: "
            f"{-(-largest.stat().st_size // 1024**2)} MiB.")
    definitions = work / "repart.d"
    definitions.mkdir(parents=True, exist_ok=True)
    (definitions / "10-esp.conf").write_text(
        "[Partition]\n"
        "Type=esp\n"
        "# Also the volume name MokManager shows when enrolling the key from disk.\n"
        "Label=KRYTIS\n"
        "Format=vfat\n"
        f"CopyFiles={esp}:/\n"
        f"SizeMinBytes={esp_mb}M\n"
        f"SizeMaxBytes={esp_mb}M\n")
    (definitions / "20-seed.conf").write_text(
        "[Partition]\n"
        "Type=root\n"
        "Label=dakota-live\n"
        f"CopyBlocks={seed}\n")
    with (out / "dakota-live.repart.json").open("wb") as handle:
        run(["systemd-repart", "--el-torito=yes", f"--el-torito-volume={VOLUME_ID}",
             "--el-torito-system=LINUX", "--el-torito-publisher=STARLIT",
             "--sector-size=512", f"--definitions={definitions}", "--empty=create",
             "--dry-run=no", "--size=auto", "--discard=no", "--offline=true", "--no-pager",
             f"--seed={REPART_SEED}", "--json=pretty", work / "disk.raw"],
            stdout=handle,
            # Without --invariant mkfs.fat stamps the volume label with the build time.
            env={**os.environ, "SYSTEMD_REPART_MKFS_OPTIONS_VFAT": "--invariant"})
    shutil.move(work / "disk.raw", out / "dakota-live.iso")
    (out / "dakota-live.json").write_text(json.dumps({
        "image_id": image_id, "manifest_digest": manifest,
        "image_reference": reference, "esp_mb": esp_mb}) + "\n")
    for produced in sorted(out.iterdir()):
        print(f"{produced.stat().st_size:>12}  {produced.name}")


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        build(Path(argv[1]), Path(argv[2]), argv[3] if len(argv) == 4 else "")
    except BuildFailed as failure:
        print(f"live ISO: {failure}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as failure:
        print(f"live ISO: {failure.cmd[0]} exited with {failure.returncode}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
