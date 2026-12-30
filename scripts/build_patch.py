r"""Build the LX04 root/ADB patch (Magisk boot + system diff blocks) OFFLINE
from YOUR OWN backup.  No prebuilt firmware image is needed or shipped.

Inputs  (created by scripts/backup.py):
  backup/partitions/boot_a.bin, boot_b.bin        stock boot images
  backup/partitions/system_a.bin, system_b.bin    stock system images

Outputs (build/):
  boot_a.img, boot_b.img                  Magisk-patched boot, ready to flash
  system_a.bin, system_b.bin              patched system images (optional, large)
  block_plan.json + blocks/sys_*.bin      7 diff ranges per slot (what gets flashed)
  adb_keys_new                            /adb_keys content (stock keys + your key)
  prop_default_new                        /system/etc/prop.default replacement
  ramdisk_prop.default                    boot ramdisk /prop.default replacement

What it does
  boot : Magisk v26.1 patch (magiskinit, magisk32/stub.xz, fstab/verity patch,
         KEEPVERITY=false, skip_initramfs -> want_initramfs), then replaces the
         ramdisk's /adb_keys (stock 3 keys + your adbkey.pub) and /prop.default
         (ro.secure=0, ro.adb.secure=0, ro.debuggable=1, persist.sys.usb.config=adb),
         adds overlay.d/init.adb.rc (USB=adb, start adbd).
  system: debugfs replaces /adb_keys (label adb_keys_file, 0644) and
          /system/etc/prop.default (label system_file, 0600), e2fsck -fn check,
          then a 4K-block diff vs stock gives 7 ranges (40960 bytes/slot).

Requirements
  Windows + Python 3.12 + WSL (Linux) with debugfs + e2fsck.
  tools/magisk/: magiskboot_x64, magiskinit, magisk32.xz, stub.xz
  ADB public key: %USERPROFILE%\.android\adbkey.pub (or --adbkey PATH)

Usage (from repo root)
  python scripts/build_patch.py --base .
  python scripts/build_patch.py --base . --skip-system
  python scripts/build_patch.py --base . --check        (inputs only, no build)
"""
import argparse
import hashlib
import gzip
import json
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

PROP_REPL = [
    (b"ro.secure=1", b"ro.secure=0"),
    (b"ro.adb.secure=1", b"ro.adb.secure=0"),
    (b"ro.debuggable=0", b"ro.debuggable=1"),
    (b"persist.sys.usb.config=none", b"persist.sys.usb.config=adb"),
    (b"persist.sys.usb.config=mtp", b"persist.sys.usb.config=adb"),
]

ADB_RC = (
    b"on early-init\n"
    b"    setprop persist.sys.usb.config adb\n"
    b"\n"
    b"on boot\n"
    b"    setprop persist.sys.usb.config adb\n"
    b"    setprop sys.usb.config adb\n"
    b"\n"
    b"on property:sys.usb.config=adb && property:sys.usb.configfs=1\n"
    b"    start adbd\n"
)

ALLOWED_RANGES = [(0, 1), (57, 59), (96, 96), (32767, 32767), (32825, 32825),
                  (65534, 65534), (196608, 196608)]
BS = 4096


def log(msg):
    print(msg, flush=True)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest().upper()


_WSL_MOUNT = None


def _wsl_mount_root():
    """Detect where WSL mounts Windows drives: usually /mnt, some setups /mnt/host."""
    global _WSL_MOUNT
    if _WSL_MOUNT is not None:
        return _WSL_MOUNT
    import subprocess as _sp
    drive = (os.environ.get("SystemDrive", "C:") or "C:")[0].lower()
    for root in ("/mnt", "/mnt/host", "/host"):
        r = _sp.run(["wsl", "-e", "sh", "-c", "test -d %s/%s && echo yes" % (root, drive)],
                    capture_output=True, text=True)
        if r.stdout.strip() == "yes":
            _WSL_MOUNT = root
            return root
    _WSL_MOUNT = "/mnt"
    return _WSL_MOUNT


def wsl_path(p):
    p = os.path.abspath(p)
    return _wsl_mount_root() + "/" + p[0].lower() + p[2:].replace("\\", "/")


def run_wsl(cmd):
    r = subprocess.run(["wsl", "-e", "sh", "-c", cmd], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("WSL failed (%d):\n  %s\n%s\n%s" %
                         (r.returncode, cmd, r.stdout[-3000:], r.stderr[-3000:]))
    return r


def need_file(p, why):
    if not os.path.exists(p):
        raise SystemExit("missing %s (%s)" % (p, why))
    return p


def read_adbkey(path):
    if not os.path.exists(path):
        raise SystemExit(
            "missing ADB public key: %s\n"
            "Generate it with:  adb keygen %s\n"
            "or point --adbkey at an existing adbkey.pub" % (path, path))
    data = open(path, "rb").read().replace(b"\r\n", b"\n").strip()
    if not data:
        raise SystemExit("empty adbkey.pub: %s" % path)
    return data + b"\n"


def preflight(base, adbkey):
    b = os.path.join(base, "backup", "partitions")
    for n in ("boot_a.bin", "boot_b.bin"):
        need_file(os.path.join(b, n), "run scripts/backup.py first")
    need_file(os.path.join(base, "tools", "magisk", "magiskboot_x64"), "tools/magisk")
    need_file(os.path.join(base, "tools", "magisk", "magiskinit"), "tools/magisk")
    need_file(os.path.join(base, "tools", "magisk", "magisk32.xz"), "tools/magisk")
    need_file(os.path.join(base, "tools", "magisk", "stub.xz"), "tools/magisk")
    need_file(adbkey, "your ADB public key")
    r = subprocess.run(["wsl", "-e", "sh", "-c", "command -v debugfs e2fsck"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise SystemExit("WSL needs Linux e2fsprogs (debugfs, e2fsck); install them in WSL.")
    log("preflight OK (backup boot images + magisk tools + adb key + WSL debugfs/e2fsck)")


# ---------------------------------------------------------------- boot ------
def patch_boot_one(base, slot, adbkey, out_dir, magisk_dir):
    stock = os.path.join(base, "backup", "partitions", "boot_%s.bin" % slot)
    ws = os.path.join(out_dir, "work_boot_" + slot)
    shutil.rmtree(ws, ignore_errors=True)
    os.makedirs(ws)
    boot = os.path.join(ws, "boot.img")
    shutil.copyfile(stock, boot)
    mb = os.path.join(ws, "magiskboot_x64")
    shutil.copyfile(os.path.join(magisk_dir, "magiskboot_x64"), mb)
    os.chmod(mb, 0o755)
    m = wsl_path(magisk_dir)

    # unpack (use WSL; exe bit needs to be set in WSL)
    run_wsl("cd '%s' && chmod +x magiskboot_x64 && ./magiskboot_x64 unpack boot.img >/dev/null" % wsl_path(ws))
    ram = os.path.join(ws, "ramdisk.cpio")
    need_file(ram, "magiskboot unpack")
    shutil.copyfile(ram, ram + ".orig")

    # read stock /adb_keys + prop.default from the ramdisk (via magiskboot cpio add from files)
    # Extract them with debug-free approach: use python gzip parse.
    ent = read_cpio(ram)
    if "adb_keys" not in ent or "prop.default" not in ent:
        raise SystemExit("ramdisk missing adb_keys/prop.default (boot_%s)" % slot)
    stock_keys, _ = ent["adb_keys"]
    stock_prop, _ = ent["prop.default"]
    new_keys = stock_keys.rstrip(b"\n") + b"\n" + adbkey
    new_prop = stock_prop
    for a, b in PROP_REPL:
        new_prop = new_prop.replace(a, b)
    open(os.path.join(ws, "_adb_keys"), "wb").write(new_keys)
    open(os.path.join(ws, "_prop.default"), "wb").write(new_prop)
    open(os.path.join(ws, "_init.adb.rc"), "wb").write(ADB_RC)
    shutil.copyfile(os.path.join(ws, "_adb_keys"),
                    os.path.join(out_dir, "adb_keys_new"))
    shutil.copyfile(os.path.join(ws, "_prop.default"),
                    os.path.join(out_dir, "ramdisk_prop.default"))

    config = os.path.join(ws, "config")
    open(config, "w").write(
        "KEEPVERITY=false\nKEEPFORCEENCRYPT=false\nPATCHVBMETAFLAG=false\n"
        "RECOVERYMODE=false\nSHA1=%s\nRANDOMSEED=0x1234567890abcdef\n"
        % hashlib.sha1(open(stock, "rb").read()).hexdigest())

    add = (
        "add 0750 init %s/magiskinit" % m,
        "mkdir 0750 overlay.d",
        "mkdir 0750 overlay.d/sbin",
        "add 0644 overlay.d/sbin/magisk32.xz %s/magisk32.xz" % m,
        "add 0644 overlay.d/sbin/stub.xz %s/stub.xz" % m,
        "patch", "backup ramdisk.cpio.orig",
        "mkdir 000 .backup",
        "add 000 .backup/.magisk %s" % wsl_path(config),
    )
    cmd = "cd '%s' && ./magiskboot_x64 cpio ramdisk.cpio %s >/dev/null" % (
        wsl_path(ws), " ".join("'%s'" % c.replace("'", "'\\''") for c in add))
    run_wsl(cmd)

    # second pass: replace adb_keys / prop.default, add overlay rc
    add2 = (
        "rm adb_keys", "add 0644 adb_keys %s" % wsl_path(os.path.join(ws, "_adb_keys")),
        "rm prop.default", "add 0600 prop.default %s" % wsl_path(os.path.join(ws, "_prop.default")),
        "rm -r overlay.d/adb_keys", "rm -r overlay.d/system", "rm overlay.d/init.adb.rc",
        "add 0750 overlay.d/init.adb.rc %s" % wsl_path(os.path.join(ws, "_init.adb.rc")),
    )
    # ignore rm failures for entries that do not exist
    cmd2 = "cd '%s' && ./magiskboot_x64 cpio ramdisk.cpio %s >/dev/null 2>&1 || true" % (
        wsl_path(ws), " ".join("'%s'" % c.replace("'", "'\\''") for c in add2))
    run_wsl(cmd2)

    run_wsl("cd '%s' && ./magiskboot_x64 hexpatch kernel 736B69705F696E697472616D667300 "
            "77616E745F696E697472616D667300 >/dev/null 2>&1 || true" % wsl_path(ws))
    run_wsl("cd '%s' && ./magiskboot_x64 repack boot.img out.img >/dev/null" % wsl_path(ws))
    out_img = os.path.join(ws, "out.img")
    need_file(out_img, "repack")
    if os.path.getsize(out_img) != 0x1000000:
        raise SystemExit("boot_%s output size %#x != 0x1000000" % (slot, os.path.getsize(out_img)))
    dst = os.path.join(out_dir, "boot_%s.img" % slot)
    shutil.copyfile(out_img, dst)
    log("boot_%s: %s sha256=%s" % (slot, dst, sha256(dst)))
    return dst


def read_cpio(path):
    raw = open(path, "rb").read()
    if raw[:2] == b"\x1f\x8b":
        cp = gzip.decompress(raw)
    else:
        cp = raw  # magiskboot unpack already decompressed the ramdisk
    pos = 0
    out = {}
    while True:
        j = cp.find(b"070701", pos)
        if j < 0:
            break
        h = cp[j:j + 110]
        if len(h) < 110:
            break
        ns = int(h[94:102], 16)
        fs = int(h[54:62], 16)
        name = cp[j + 110:j + 110 + ns - 1].decode("utf-8", "replace")
        ds = (j + 110 + ns + 3) & ~3
        out[name] = (cp[ds:ds + fs], int(h[14:22], 16))
        pos = (ds + fs + 3) & ~3
    return out


# -------------------------------------------------------------- system ------
def patch_system_slot(base, slot, adbkey, out_dir, sys_a_keys):
    stock = os.path.join(base, "backup", "partitions", "system_%s.bin" % slot)
    need_file(stock, "run scripts/backup.py first")
    patched = os.path.join(out_dir, "system_%s.bin" % slot)
    shutil.copyfile(stock, patched)

    # build adb_keys_new = stock /adb_keys (from system_a) + user key, once
    keys_file = os.path.join(out_dir, "adb_keys_new")
    prop_file = os.path.join(out_dir, "prop_default_new")
    tmpk = os.path.join(out_dir, "_stock_adb_keys_%s.tmp" % slot)
    run_wsl("debugfs -R 'dump /adb_keys %s' '%s' >/dev/null 2>&1" %
            (wsl_path(tmpk), wsl_path(stock)))
    need_file(tmpk, "stock /adb_keys in system_%s" % slot)
    data = open(tmpk, "rb").read().rstrip(b"\n") + b"\n" + adbkey
    open(keys_file, "wb").write(data)
    os.remove(tmpk)

    # prop_default_new: read stock from stock system_a (same for both slots), apply changes
    if not os.path.exists(prop_file):
        tmp = os.path.join(out_dir, "_stock_prop.tmp")
        run_wsl("debugfs -R 'dump /system/etc/prop.default %s' '%s' >/dev/null 2>&1" %
                (wsl_path(tmp), wsl_path(stock)))
        p = open(tmp, "rb").read()
        for a, b in PROP_REPL:
            p = p.replace(a, b)
        open(prop_file, "wb").write(p)
        os.remove(tmp)

    # debugfs patch: /adb_keys and /system/etc/prop.default
    d = wsl_path(patched)
    k = wsl_path(keys_file)
    pr = wsl_path(prop_file)
    cmds = (
        "debugfs -w -R 'rm /adb_keys' '{d}' >/dev/null 2>&1 || true; "
        "debugfs -w -R 'write {k} /adb_keys' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'set_inode_field /adb_keys mode 0100644' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'set_inode_field /adb_keys uid 0' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'set_inode_field /adb_keys gid 0' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'ea_set /adb_keys security.selinux u:object_r:adb_keys_file:s0' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'rm /system/etc/prop.default' '{d}' >/dev/null 2>&1 || true; "
        "debugfs -w -R 'write {p} /system/etc/prop.default' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'set_inode_field /system/etc/prop.default mode 0100600' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'set_inode_field /system/etc/prop.default uid 0' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'set_inode_field /system/etc/prop.default gid 0' '{d}' >/dev/null 2>&1; "
        "debugfs -w -R 'ea_set /system/etc/prop.default security.selinux u:object_r:system_file:s0' '{d}' >/dev/null 2>&1"
    ).format(d=d, k=k, p=pr)
    run_wsl(cmds)
    # verify labels/sizes and fsck
    out = run_wsl("debugfs -R 'stat /adb_keys' '{d}' 2>/dev/null | grep -E 'Inode:|Mode:|Size:|security.selinux'; "
                  "debugfs -R 'stat /system/etc/prop.default' '{d}' 2>/dev/null | grep -E 'Inode:|Mode:|Size:|security.selinux'; "
                  "e2fsck -fn '{d}' 2>&1 | tail -1".format(d=d))
    log("system_%s patched:" % slot)
    for line in out.stdout.strip().splitlines():
        log("   " + line.strip())
    if "Inode:" not in out.stdout or "/:" not in out.stdout:
        raise SystemExit("system_%s patch verification failed" % slot)

    # diff against stock in 4K blocks
    ranges = diff_ranges(stock, patched)
    log("system_%s diff ranges: %s" % (slot, ranges))
    return patched, ranges


def diff_ranges(stock, patched, bs=BS):
    size = os.path.getsize(stock)
    if size != os.path.getsize(patched):
        raise SystemExit("size changed: %d -> %d" % (size, os.path.getsize(patched)))
    a = open(stock, "rb")
    b = open(patched, "rb")
    ranges = []
    off = 0
    while off < size:
        ba = a.read(bs)
        bb = b.read(bs)
        if ba != bb:
            blk = off // bs
            if ranges and blk == ranges[-1][1] + 1:
                ranges[-1][1] = blk
            else:
                ranges.append([blk, blk])
        off += bs
    return [tuple(r) for r in ranges]


def slice_ranges(base, out_dir, patched, ranges, slot):
    blkdir = os.path.join(out_dir, "blocks")
    os.makedirs(blkdir, exist_ok=True)
    rows = []
    with open(patched, "rb") as f:
        for lo, hi in ranges:
            n = hi - lo + 1
            f.seek(lo * BS)
            data = f.read(n * BS)
            fn = os.path.join(blkdir, "sys_%s_blk%06d_%d.bin" % (slot, lo, n))
            open(fn, "wb").write(data)
            rows.append({"lo": lo, "hi": hi, "n": n, "off": lo * BS,
                         "len": n * BS, "file": "blocks/" + os.path.basename(fn),
                         "sha256": hashlib.sha256(data).hexdigest().upper()})
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=".", help="repository root (default: current dir)")
    ap.add_argument("--adbkey", default=None, help="path to adbkey.pub (default %%USERPROFILE%%\\.android\\adbkey.pub)")
    ap.add_argument("--skip-boot", action="store_true")
    ap.add_argument("--skip-system", action="store_true")
    ap.add_argument("--check", action="store_true", help="only check inputs, build nothing")
    args = ap.parse_args()

    base = os.path.abspath(args.base)
    adbkey_path = args.adbkey or os.path.join(
        os.environ.get("USERPROFILE", os.path.expanduser("~")), ".android", "adbkey.pub")
    preflight(base, adbkey_path)
    if args.check:
        log("CHECK ONLY DONE (nothing built)")
        return
    adbkey = read_adbkey(adbkey_path)
    out_dir = os.path.join(base, "build")
    os.makedirs(out_dir, exist_ok=True)

    if not args.skip_boot:
        for slot in ("a", "b"):
            patch_boot_one(base, slot, adbkey, out_dir, os.path.join(base, "tools", "magisk"))

    if not args.skip_system:
        plan = {}
        sys_keys = None
        for slot in ("a", "b"):
            patched, ranges = patch_system_slot(base, slot, adbkey, out_dir, sys_keys)
            if sys_keys is None:
                sys_keys = os.path.join(out_dir, "adb_keys_new")
            plan[slot] = slice_ranges(base, out_dir, patched, ranges, slot)
        json.dump(plan, open(os.path.join(out_dir, "block_plan.json"), "w"), indent=1)
        log("block_plan.json written (%d ranges/slot)" % len(plan["a"]))

    log("BUILD DONE -> %s" % out_dir)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


