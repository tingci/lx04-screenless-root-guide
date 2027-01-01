"""Restore ONLY the para (boot-control / misc) partition from your backup.

Needed when an automatic OTA update switched the active A/B slot and the device
now boots the other (unpatched) slot, e.g. USB enumerates MTP 0E8D:2008 and
`adb devices` is empty while the patched slot (boot_a/system_a) is still intact.
Writing back backup/partitions/para.bin switches the active slot back without
touching boot/system/userdata.

The current para is read and saved to logs/para_before_restore.bin first, so the
slot change is reversible.

The device must be in BROM when the script starts waiting.
On completion it shuts down (bootmode=0): unplug, wait 5s, replug WITHOUT key.

Usage (from repo root):
  python scripts/restore_para.py --base . --check
  python scripts/restore_para.py --base .
"""
import argparse
import hashlib
import logging
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PARA_SIZE = 0x80000


def log(base, m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    with open(os.path.join(base, "logs", "restore_para.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest().upper()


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
        raise RuntimeError("no BROM device (unplug 5s, hold VOL+, plug in)")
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


def preflight(base, logf):
    para = os.path.join(base, "backup", "partitions", "para.bin")
    if not os.path.exists(para):
        raise SystemExit("missing %s -- run scripts/backup.py first" % para)
    if os.path.getsize(para) != PARA_SIZE:
        raise SystemExit("para backup size %#x != %#x" % (os.path.getsize(para), PARA_SIZE))
    logf("preflight OK: para backup sha256=%s" % sha256(para))
    return para


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=".")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    base = os.path.abspath(args.base)
    logf = lambda m: log(base, m)
    para_backup = preflight(base, logf)
    if args.check:
        logf("CHECK ONLY DONE (no device touched)")
        return

    mtk = connect_mtk(base, logf)
    fs = mtk.daloader.daconfig.storage.flashsize
    logf("flashsize=%#x" % fs)
    if fs != 0xE2000000:
        raise RuntimeError("unexpected flashsize %#x" % fs)

    _, g = mtk.daloader.get_gpt()
    names = [p.name for p in g.partentries] if g else []
    logf("GPT partitions: %d" % len(names))
    if len(names) != 27 or "para" not in names:
        raise RuntimeError("not the LX04 GPT")

    ok, p = mtk.daloader.detect_partition("para", "user")
    if not ok:
        raise RuntimeError("partition not found: para")
    addr = p.sector * 512
    plen = p.sectors * 512
    if plen != PARA_SIZE:
        raise RuntimeError("para size on device %#x != %#x" % (plen, PARA_SIZE))
    logf("para @%#x len %#x" % (addr, plen))

    # 1) save current para first (reversible)
    before = os.path.join(base, "logs", "para_before_restore.bin")
    os.makedirs(os.path.dirname(before), exist_ok=True)
    mtk.daloader.readflash(addr=addr, length=plen, filename=before,
                           parttype="user", display=False)
    logf("current para saved -> %s (sha256=%s)" % (before, sha256(before)[:16]))

    # 2) write back the backup
    logf("write para <- %s" % para_backup)
    if not mtk.daloader.writeflash(addr=addr, length=plen, filename=para_backup,
                                   parttype="user", display=True):
        raise RuntimeError("write para failed")
    logf("  OK")

    # 3) read back and verify
    after = os.path.join(base, "logs", "para_after_restore.bin")
    mtk.daloader.readflash(addr=addr, length=plen, filename=after,
                           parttype="user", display=False)
    h = sha256(after)
    if h != sha256(para_backup):
        raise RuntimeError("para read-back sha mismatch: %s" % h)
    logf("read-back para sha OK (%s)" % h[:16])

    logf("shutdown (bootmode=0): unplug, wait 5s, replug WITHOUT key to boot")
    mtk.daloader.shutdown(bootmode=0)
    logf("RESTORE-PARA DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
