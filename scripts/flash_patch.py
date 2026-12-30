"""Flash the root/ADB patch built by build_patch.py (single BROM session).

Reads build/boot_a.img, build/boot_b.img, build/block_plan.json,
build/blocks/*.bin.  Writes boot_a/b and the 7 small diff ranges of
system_a/b (each 40960 bytes), then shuts down.

The device must be in BROM when the script starts waiting.
On completion it shuts down (bootmode=0): unplug, wait 5s, replug WITHOUT key.

Usage (from repo root):
  python scripts/flash_patch.py --base .
  python scripts/flash_patch.py --base . --check      # offline checks only
"""
import argparse
import hashlib
import json
import logging
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def log(base, m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    with open(os.path.join(base, "logs", "flash_patch.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest().upper()


def preflight(base, logf):
    build = os.path.join(base, "build")
    for n in ("boot_a.img", "boot_b.img", "block_plan.json"):
        p = os.path.join(build, n)
        if not os.path.exists(p):
            raise SystemExit("missing %s -- run scripts/build_patch.py first" % p)
    if os.path.getsize(os.path.join(build, "boot_a.img")) != 0x1000000:
        raise SystemExit("boot_a.img size != 0x1000000")
    if os.path.getsize(os.path.join(build, "boot_b.img")) != 0x1000000:
        raise SystemExit("boot_b.img size != 0x1000000")
    plan = json.load(open(os.path.join(build, "block_plan.json"), encoding="utf-8"))
    for s in ("a", "b"):
        if not plan.get(s):
            raise SystemExit("block_plan.json empty for slot %s" % s)
        for r in plan[s]:
            fp = os.path.join(build, r["file"])
            if not os.path.exists(fp) or os.path.getsize(fp) != r["len"]:
                raise SystemExit("bad block file: %s" % fp)
            if sha256(fp) != r["sha256"].upper():
                raise SystemExit("block file sha mismatch: %s" % fp)
    b = os.path.join(build, "boot_a.img")
    logf("preflight OK: boot_a/b + %d ranges/slot (sha verified)" % len(plan["a"]))
    return plan, build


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


def write_at(mtk, addr, length, path, parttype="user"):
    if not mtk.daloader.writeflash(addr=addr, length=length, filename=path,
                                   parttype=parttype, display=True):
        raise RuntimeError("write failed: %s @%#x" % (path, addr))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=".")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    base = os.path.abspath(args.base)
    logf = lambda m: log(base, m)
    plan, build = preflight(base, logf)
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
    if len(names) != 27 or "system_a" not in names:
        raise RuntimeError("not the LX04 GPT: %s" % names)

    for slot in ("a", "b"):
        nm = "boot_%s" % slot
        ok, p = mtk.daloader.detect_partition(nm, "user")
        if not ok:
            raise RuntimeError("partition not found: %s" % nm)
        plen = p.sectors * 512
        if plen != 0x1000000:
            raise RuntimeError("%s size %#x != 0x1000000" % (nm, plen))
        logf("write %s @%#x" % (nm, p.sector * 512))
        write_at(mtk, p.sector * 512, plen, os.path.join(build, "boot_%s.img" % slot))
        logf("  OK")

    for slot in ("a", "b"):
        nm = "system_%s" % slot
        ok, p = mtk.daloader.detect_partition(nm, "user")
        if not ok:
            raise RuntimeError("partition not found: %s" % nm)
        base_addr = p.sector * 512
        if p.sectors * 512 != 0x38000000:
            raise RuntimeError("%s size %#x != 0x38000000" % (nm, p.sectors * 512))
        logf("%s: %d diff ranges @%#x" % (nm, len(plan[slot]), base_addr))
        for r in plan[slot]:
            fp = os.path.join(build, r["file"])
            write_at(mtk, base_addr + r["off"], r["len"], fp)
            logf("  +%#x len %#x OK" % (r["off"], r["len"]))

    logf("shutdown (bootmode=0): unplug, wait 5s, replug WITHOUT key to boot")
    mtk.daloader.shutdown(bootmode=0)
    logf("FLASH-PATCH DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
