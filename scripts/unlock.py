"""Unlock the LX04 bootloader (seccfg) via BROM.

Needed before flashing a Magisk-patched boot image: a locked bootloader
rejects it.  The tool writes the seccfg unlock state with the device's own
HACC key (mtkclient `seccfg('unlock')`).

The device must be in BROM when the script starts waiting.
On completion it shuts down (bootmode=0): unplug, 5 s, replug without a key.

Usage (from repo root):
  python scripts/unlock.py --base .
  python scripts/unlock.py --base . --read        (print current seccfg only)
"""
import argparse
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
    with open(os.path.join(base, "logs", "unlock.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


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
    pre = os.path.join(base, "backup", "preloader.bin")
    if os.path.exists(pre):
        config.preloader = open(pre, "rb").read()
        config.preloader_filename = pre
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


def read_seccfg(mtk, logf, base):
    ok, p = mtk.daloader.detect_partition("seccfg", "user")
    if not ok:
        raise RuntimeError("seccfg partition not found")
    addr = p.sector * 512
    length = p.sectors * 512
    cur = mtk.daloader.readflash(addr=addr, length=length, filename="",
                                 parttype="user", display=False)
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    out = os.path.join(base, "logs", "seccfg_current.bin")
    open(out, "wb").write(cur)
    magic, ver, size, lock = struct.unpack("<IIII", cur[:16])
    logf("seccfg @%#x len %#x; magic=%#x ver=%d lock_state=%d (1=locked,3=unlocked)"
         % (addr, length, magic, ver, lock))
    logf("saved current seccfg to %s" % out)
    return addr, length, cur


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=".")
    ap.add_argument("--read", action="store_true")
    args = ap.parse_args()
    base = os.path.abspath(args.base)
    logf = lambda m: log(base, m)
    mtk = connect_mtk(base, logf)
    fs = mtk.daloader.daconfig.storage.flashsize
    logf("flashsize=%#x" % fs)
    if fs != 0xE2000000:
        raise RuntimeError("unexpected flashsize %#x" % fs)
    addr, length, cur = read_seccfg(mtk, logf, base)
    if args.read:
        mtk.daloader.shutdown(bootmode=0)
        return
    logf("calling seccfg('unlock') ...")
    res = mtk.daloader.seccfg("unlock")
    logf("result: %r" % (res,))
    if not (isinstance(res, tuple) and res[0]):
        logf("Unlock failed. If the seccfg on flash came from another device, restore YOUR")
        logf("own seccfg backup first (scripts/restore_stock.py can rewrite partitions), then retry.")
        raise RuntimeError("seccfg unlock failed: %r" % (res,))
    _, _, cur2 = read_seccfg(mtk, logf, base)
    magic, ver, size, lock = struct.unpack("<IIII", cur2[:16])
    logf("after unlock: lock_state=%d %s" % (lock, "OK" if lock == 3 else "UNEXPECTED"))
    logf("shutdown (bootmode=0): unplug, wait 5s, replug WITHOUT key")
    mtk.daloader.shutdown(bootmode=0)
    logf("UNLOCK DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
