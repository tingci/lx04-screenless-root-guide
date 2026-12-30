"""Restore the device to stock using the backup made BEFORE flashing.

Writes back (single BROM session):
  * all backed-up GPT partitions (from backup/partitions/*.bin)
  * preloader_boot1.bin -> eMMC boot1 (and boot2 if present)
  * GPT itself if backup/_gpt_primary.bin exists
  * then shuts down.

The device must be in BROM when the script starts waiting.

Usage (from repo root):
  python scripts/restore_stock.py --base .
  python scripts/restore_stock.py --base . --check        # offline only
  python scripts/restore_stock.py --base . --no-preloader # skip boot1/boot2
"""
import argparse
import hashlib
import logging
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def log(base, m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    with open(os.path.join(base, "logs", "restore.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest().upper()


def parse_gpt(d):
    h = d.find(b"EFI PART")
    if h < 0:
        return {}
    hd = d[h:h + 92]
    ple = struct.unpack("<Q", hd[72:80])[0]
    npe = struct.unpack("<I", hd[80:84])[0]
    pes = struct.unpack("<I", hd[84:88])[0]
    ent = d[ple * 512:ple * 512 + npe * pes] if h != 0x4000 else d[:npe * pes]
    parts = {}
    for i in range(npe):
        e = ent[i * pes:(i + 1) * pes]
        if len(e) < 128 or e[:16] == b"\0" * 16:
            continue
        nm = e[56:128].decode("utf-16-le").rstrip("\x00")
        f, l = struct.unpack("<QQ", e[32:48])
        parts[nm] = (f * 512, (l - f + 1) * 512)
    return parts


def preflight(base, logf):
    b = os.path.join(base, "backup")
    pdir = os.path.join(b, "partitions")
    if not os.path.isdir(pdir):
        raise SystemExit("missing backup/partitions -- run scripts/backup.py first")
    files = [f for f in os.listdir(pdir) if f.endswith(".bin")]
    if not files:
        raise SystemExit("backup/partitions is empty")
    gptp = os.path.join(b, "_gpt_primary.bin")
    if os.path.exists(gptp):
        parts = parse_gpt(open(gptp, "rb").read())
        logf("GPT from backup: %d partitions" % len(parts))
        for nm, (off, ln) in sorted(parts.items()):
            p = os.path.join(pdir, nm + ".bin")
            if not os.path.exists(p):
                logf("  WARN no backup for %s (skipped)" % nm)
            elif os.path.getsize(p) != ln:
                logf("  WARN size mismatch %s: %d != %d" % (nm, os.path.getsize(p), ln))
    for n in ("preloader_boot1.bin", "preloader_boot2.bin"):
        p = os.path.join(b, n)
        if not os.path.exists(p):
            logf("note: %s missing (preloader restore skipped)" % n)
    logf("preflight OK: %d partition backups" % len(files))
    return pdir


def wait_for_brom(timeout):
    import libusb_package, usb.core
    be = libusb_package.get_libusb1_backend()
    end = time.time() + timeout
    while time.time() < end:
        for pid in (0x0003, 0x2000):
            if usb.core.find(idVendor=0x0E8D, idProduct=pid, backend=be) is not None:
                return pid
        time.sleep(0.02)
    return None


def connect_mtk(base, logf):
    tools = os.path.join(base, "tools", "mtkclient")
    sys.path.insert(0, tools)
    from mtkclient.config.mtk_config import MtkConfig
    from mtkclient.Library.mtk_class import Mtk
    from mtkclient.Library.DA.mtk_da_handler import DaHandler
    from mtkclient.Library.Partitions.gpt import GptSettings

    logf("waiting for BROM device ...")
    pid = wait_for_brom(1800)
    if pid is None:
        raise RuntimeError("no BROM device")
    logf("BROM/Preloader detected: 0x%04x" % pid)
    config = MtkConfig(loglevel=logging.INFO, gui=None, guiprogress=None)
    config.reconnect = False
    config.gpt_settings = GptSettings(0, 0, 0)
    _pre = os.path.join(base, "backup", "preloader.bin")
    if os.path.exists(_pre):
        config.preloader = open(_pre, "rb").read()
        config.preloader_filename = _pre
    mtk = Mtk(config=config, loglevel=logging.INFO, serialportname=None)
    config.set_peek(mtk.daloader.peek)
    da = DaHandler(mtk, logging.INFO)
    mtk.port.cdc.connected = False
    if not mtk.preloader.init(directory=tools):
        raise RuntimeError("preloader handshake failed")
    mtk = da.configure_da(mtk)
    if mtk is None:
        raise RuntimeError("configure_da failed")
    logf("connected + DA ready")
    return mtk


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=".")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--no-preloader", action="store_true")
    args = ap.parse_args()
    base = os.path.abspath(args.base)
    logf = lambda m: log(base, m)
    pdir = preflight(base, logf)
    if args.check:
        logf("CHECK ONLY DONE")
        return

    mtk = connect_mtk(base, logf)
    fs = mtk.daloader.daconfig.storage.flashsize
    logf("flashsize=%#x" % fs)
    if fs != 0xE2000000:
        raise RuntimeError("unexpected flashsize %#x" % fs)

    # GPT first (if backed up): write backup GPT, then primary GPT
    gptb = os.path.join(base, "backup", "_gpt_backup.bin")
    gptp = os.path.join(base, "backup", "_gpt_primary.bin")
    if os.path.exists(gptp):
        hdr = open(gptp, "rb").read()
        if len(hdr) != 0x4400 or hdr[0x200:0x208] != b"EFI PART":
            raise RuntimeError("_gpt_primary.bin is not a valid primary GPT backup")
        alt = struct.unpack("<Q", hdr[0x200 + 32:0x200 + 40])[0]
        num = struct.unpack("<I", hdr[0x200 + 80:0x200 + 84])[0]
        esz = struct.unpack("<I", hdr[0x200 + 84:0x200 + 88])[0]
        ents = (num * esz + 0x1FF) // 0x200
        if os.path.exists(gptb):
            bd = open(gptb, "rb").read()
            if len(bd) >= 512 and bd[-512:-504] == b"EFI PART":
                logf("write backup GPT (%d bytes @%#x)" % (len(bd), (alt - ents) * 512))
                if not mtk.daloader.writeflash(addr=(alt - ents) * 512, length=len(bd),
                                               wdata=bytearray(bd), parttype="user", display=True):
                    raise RuntimeError("backup GPT write failed")
                logf("  OK")
            else:
                logf("WARN _gpt_backup.bin has no trailing EFI PART header; skipping backup GPT")
        logf("write primary GPT <- _gpt_primary.bin")
        if not mtk.daloader.writeflash(addr=0, length=len(hdr), filename=gptp,
                                       parttype="user", display=True):
            raise RuntimeError("primary GPT write failed")
        logf("  OK")

    _, g = mtk.daloader.get_gpt()
    names = [p.name for p in g.partentries] if g else []
    logf("GPT partitions now: %d" % len(names))

    # all backed-up partitions
    for nm in sorted(names):
        fp = os.path.join(pdir, nm + ".bin")
        if not os.path.exists(fp):
            continue
        ok, p = mtk.daloader.detect_partition(nm, "user")
        if not ok:
            logf("  skip %s (partition missing)" % nm)
            continue
        plen = p.sectors * 512
        sz = os.path.getsize(fp)
        if sz != plen:
            logf("  WARN %s size %#x != partition %#x (writing min)" % (nm, sz, plen))
        wlen = min(sz, plen)
        logf("write %-12s @%#x len %#x" % (nm, p.sector * 512, wlen))
        if not mtk.daloader.writeflash(addr=p.sector * 512, length=wlen,
                                       filename=fp, parttype="user", display=True):
            raise RuntimeError("write failed: %s" % nm)
        logf("  OK")

    # preloader boot partitions
    if not args.no_preloader:
        for name, fn in (("boot1", "preloader_boot1.bin"), ("boot2", "preloader_boot2.bin")):
            fp = os.path.join(base, "backup", fn)
            if not os.path.exists(fp):
                logf("skip %s (no backup)" % name)
                continue
            logf("write %s <- %s" % (name, fn))
            if not mtk.daloader.writeflash(addr=0, length=os.path.getsize(fp),
                                           filename=fp, parttype=name, display=True):
                raise RuntimeError("write failed: %s" % name)
            logf("  OK")

    logf("shutdown (bootmode=0): unplug, wait 5s, replug without key")
    mtk.daloader.shutdown(bootmode=0)
    logf("RESTORE DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
