"""Back up everything needed from a stock LX04 (single BROM connection).

Writes into <base>/backup/:
  _gpt_primary.bin, _gpt_backup.bin        raw GPT header+entries (from flash)
  partitions/<name>.bin                      every GPT partition (except userdata)
  preloader_boot1.bin, preloader_boot2.bin   eMMC boot partitions (2 MiB each)
  preloader.bin                              preloader extracted from boot1 (for DA config)
  backup_info.json                           sizes + sha256, for validate_backup.py

`userdata` is skipped by default (huge, not needed); pass --userdata to include it.

The device must be in BROM (unplug 5s, hold VOL+, plug in) when the script starts.
It shuts down (bootmode=0) at the end: unplug 5s, replug WITHOUT any key to boot.

Usage (from this repo root):
  python scripts/backup.py
  python scripts/backup.py --userdata          # also include userdata (~1.1 GB)
  python scripts/backup.py --dry-run           # just show what would be read
"""
import argparse
import hashlib
import json
import logging
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def log(base, m):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
    print(line, flush=True)
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    with open(os.path.join(base, "logs", "backup.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest().upper()


def find_preloader(backup_dir):
    """Extract the preloader image from boot1 (offset 0x800, length at +0x20)."""
    b1 = os.path.join(backup_dir, "preloader_boot1.bin")
    if not os.path.exists(b1):
        return None
    data = open(b1, "rb").read()
    if data[:16] != b"EMMC_BOOT\x00\x00\x00\x01\x00\x00\x00":
        # not the expected eMMC boot1 layout; fall back to searching for the MMM header
        idx = data.find(b"\x4d\x4d\x4d\x01\x38\x00\x00\x00")
        if idx < 0:
            return None
    else:
        idx = 0x800
    if data[idx:idx + 4] != b"\x4d\x4d\x4d\x01":
        return None
    length = struct.unpack("<I", data[idx + 0x20:idx + 0x24])[0]
    if not (0 < length <= len(data) - idx):
        return None
    return data[idx:idx + length], idx, length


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


def connect_mtk(base, log_fn):
    from mtkclient.config.mtk_config import MtkConfig
    from mtkclient.Library.mtk_class import Mtk
    from mtkclient.Library.DA.mtk_da_handler import DaHandler
    from mtkclient.Library.Partitions.gpt import GptSettings

    tools = os.path.join(base, "tools", "mtkclient")
    sys.path.insert(0, tools)

    log_fn("waiting for BROM device (timeout 1800s) ...")
    pid = wait_for_brom(1800)
    if pid is None:
        raise RuntimeError("no BROM device (check: unplug 5s, hold VOL+, plug in)")
    log_fn("BROM/Preloader detected: 0x%04x" % pid)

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
    log_fn("connected + DA ready")
    return mtk


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=".", help="repository root (default: this dir)")
    ap.add_argument("--userdata", action="store_true", help="also back up userdata (~1.1 GB)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    base = os.path.abspath(args.base)
    backup = os.path.join(base, "backup")
    parts_dir = os.path.join(backup, "partitions")
    os.makedirs(parts_dir, exist_ok=True)
    logf = lambda m: log(base, m)

    if args.dry_run:
        logf("dry run only: no device touched. outputs -> %s" % backup)
        logf("partitions: all GPT partitions except userdata (pass --userdata to include)")
        logf("also: preloader_boot1.bin, preloader_boot2.bin, preloader.bin")
        return

    mtk = connect_mtk(base, logf)
    fs = mtk.daloader.daconfig.storage.flashsize
    logf("flashsize=%#x (expect 0xe2000000 for LX04 3.5 GiB)" % fs)
    if fs != 0xE2000000:
        logf("WARNING: flashsize differs from LX04 (0xe2000000) -- continuing anyway")

    # --- GPT ---
    data, g = mtk.daloader.get_gpt()
    if g is None:
        raise RuntimeError("cannot read GPT")
    names = [p.name for p in g.partentries]
    # save the full primary GPT area (LBA0..34 = 0x4400 bytes) and backup GPT area
    # (header + entries at the end of the disk) so restore_stock.py can put both back.
    gpt_primary = os.path.join(backup, "_gpt_primary.bin")
    ok = mtk.daloader.readflash(addr=0, length=0x4400, filename=gpt_primary,
                                parttype="user", display=False)
    if not os.path.exists(gpt_primary) or os.path.getsize(gpt_primary) != 0x4400:
        raise RuntimeError("failed to back up primary GPT (0x4400)")
    hdr = open(gpt_primary, "rb").read()
    if hdr[0x200:0x208] != b"EFI PART":
        raise RuntimeError("primary GPT backup has no EFI PART header")
    # locate backup GPT via the header's alternate LBA and entry table
    import struct as _st
    alt_lba = _st.unpack("<Q", hdr[0x200 + 32:0x200 + 40])[0]
    ent_lba = _st.unpack("<Q", hdr[0x200 + 72:0x200 + 80])[0]
    num = _st.unpack("<I", hdr[0x200 + 80:0x200 + 84])[0]
    esz = _st.unpack("<I", hdr[0x200 + 84:0x200 + 88])[0]
    gpt_backup = os.path.join(backup, "_gpt_backup.bin")
    # backup GPT = [entries ...][header] right before the alternate LBA.
    # entries = ceil(num*esz / 512) sectors; header is the last 512-byte block.
    ent_sectors = (num * esz + 0x1FF) // 0x200
    b_off = (alt_lba - ent_sectors) * 512
    b_len = ent_sectors * 512 + 512
    ok1 = mtk.daloader.readflash(addr=b_off, length=b_len,
                                 filename=gpt_backup, parttype="user", display=False)
    if not os.path.exists(gpt_backup) or os.path.getsize(gpt_backup) < 512:
        raise RuntimeError("failed to back up backup GPT")
    info_gpt = {"primary": gpt_primary, "backup": gpt_backup,
                "alt_lba": alt_lba, "entry_lba": ent_lba, "num": num, "esz": esz}
    logf("GPT: %d partitions, last=%s" % (len(names), names[-1] if names else "?"))
    if len(names) != 27:
        logf("WARNING: %d partitions (LX04 stock has 27)" % len(names))

    info = {"flashsize": fs, "gpt_sha256": sha256(gpt), "partitions": {},
            "preloader_boot1_sha256": None, "preloader_boot2_sha256": None,
            "preloader_sha256": None}

    # --- all partitions (except userdata unless asked) ---
    for p in g.partentries:
        nm = p.name
        if nm in ("userdata",) and not args.userdata:
            logf("skip %-12s (userdata; use --userdata)" % nm)
            continue
        addr = p.sector * 512
        length = p.sectors * 512
        out = os.path.join(parts_dir, nm + ".bin")
        logf("read %-12s @%#x len %#x" % (nm, addr, length))
        ok = mtk.daloader.readflash(addr=addr, length=length, filename=out,
                                    parttype="user", display=True)
        if not os.path.exists(out) or os.path.getsize(out) != length:
            raise RuntimeError("backup failed for %s (ok=%r)" % (nm, ok))
        info["partitions"][nm] = {"size": length, "addr": addr, "sha256": sha256(out)}
        logf("  OK sha256=%s" % info["partitions"][nm]["sha256"][:16])

    # --- eMMC boot partitions (preloader boot1/boot2) ---
    for name, outname in (("boot1", "preloader_boot1.bin"), ("boot2", "preloader_boot2.bin")):
        out = os.path.join(backup, outname)
        logf("read %s (2 MiB)" % name)
        ok = mtk.daloader.readflash(addr=0, length=0x200000, filename=out,
                                    parttype=name, display=True)
        if not os.path.exists(out) or os.path.getsize(out) != 0x200000:
            raise RuntimeError("backup failed for %s" % name)
        info["%s_sha256" % outname[:-4]] = sha256(out)
        logf("  OK")
        if name == "boot1":
            pl = find_preloader(backup)
            if pl:
                data_pl, idx, length = pl
                ppath = os.path.join(backup, "preloader.bin")
                open(ppath, "wb").write(data_pl)
                info["preloader_sha256"] = sha256(ppath)
                logf("  extracted preloader.bin (%d bytes @boot1+%#x)" % (length, idx))
            else:
                logf("  WARNING: could not extract preloader from boot1")

    with open(os.path.join(backup, "backup_info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    logf("backup_info.json written (%d partitions)" % len(info["partitions"]))

    logf("shutdown (bootmode=0): unplug, wait 5s, replug WITHOUT key to boot")
    mtk.daloader.shutdown(bootmode=0)
    logf("BACKUP DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)

