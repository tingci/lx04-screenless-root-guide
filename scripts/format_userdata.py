"""Format ONLY userdata (needed when /data cannot mount: FBE data from an old
Android version or mismatched metadata).  Does NOT touch any other partition.

The device must be in BROM when the script starts waiting.
On completion it shuts down (bootmode=0): unplug, wait 5s, replug WITHOUT key.

Usage (from repo root):
  python scripts/format_userdata.py --base .
  python scripts/format_userdata.py --base . --check
"""
import argparse
import logging
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def log(base, m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    with open(os.path.join(base, "logs", "format_userdata.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def preflight(logf):
    logf("preflight OK (no local files needed; device must be LX04 layout)")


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
    args = ap.parse_args()
    base = os.path.abspath(args.base)
    logf = lambda m: log(base, m)
    preflight(logf)
    if args.check:
        logf("CHECK ONLY DONE")
        return
    mtk = connect_mtk(base, logf)
    fs = mtk.daloader.daconfig.storage.flashsize
    logf("flashsize=%#x" % fs)
    if fs != 0xE2000000:
        raise RuntimeError("unexpected flashsize %#x" % fs)
    _, g = mtk.daloader.get_gpt()
    names = [p.name for p in g.partentries] if g else []
    logf("GPT partitions: %d" % len(names))
    if len(names) != 27 or "userdata" not in names:
        raise RuntimeError("not the LX04 GPT")
    ok, p = mtk.daloader.detect_partition("userdata", "user")
    if not ok:
        raise RuntimeError("userdata partition not found")
    addr = p.sector * 512
    plen = p.sectors * 512
    logf("userdata @%#x len %#x -> formatting" % (addr, plen))
    if not mtk.daloader.formatflash(addr, plen, "userdata", "user", display=True):
        raise RuntimeError("formatflash(userdata) failed")
    logf("userdata FORMAT OK")
    logf("shutdown (bootmode=0): unplug, wait 5s, replug WITHOUT key")
    mtk.daloader.shutdown(bootmode=0)
    logf("FORMAT-USERDATA DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
