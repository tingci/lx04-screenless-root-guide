"""Check the backup made by scripts/backup.py before using it.

Validates backup/_gpt_primary.bin + backup/partitions/*.bin against the GPT
partition table (sizes) and prints a short summary.  Read-only, no device.

Usage (from repo root):
  python scripts/validate_backup.py --base .
"""
import argparse
import os
import struct
import sys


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


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=".")
    args = ap.parse_args()
    base = os.path.abspath(args.base)
    gptp = os.path.join(base, "backup", "_gpt_primary.bin")
    pdir = os.path.join(base, "backup", "partitions")
    errors = 0
    if not os.path.exists(gptp):
        print("ERROR: missing %s" % gptp)
        sys.exit(1)
    parts = parse_gpt(open(gptp, "rb").read())
    print("GPT partitions: %d" % len(parts))
    if len(parts) != 27:
        print("WARN: expected 27 partitions for LX04, got %d" % len(parts))
    n_ok = 0
    for nm, (off, ln) in sorted(parts.items()):
        fp = os.path.join(pdir, nm + ".bin")
        if not os.path.exists(fp):
            tag = "MISSING"
            if nm == "userdata":
                tag += " (skipped by default -- fine)"
            else:
                errors += 1
        else:
            sz = os.path.getsize(fp)
            if sz == ln:
                n_ok += 1
                tag = "OK"
            else:
                errors += 1
                tag = "SIZE %#x != %#x" % (sz, ln)
        print("  %-12s %s" % (nm, tag))
    for extra, exp in (("preloader_boot1.bin", 0x200000), ("preloader_boot2.bin", 0x200000)):
        fp = os.path.join(base, "backup", extra)
        if os.path.exists(fp) and os.path.getsize(fp) == exp:
            print("  %-20s OK" % extra)
        else:
            print("  %-20s MISSING/BAD" % extra)
            errors += 1
    for extra in ("_gpt_primary.bin", "preloader.bin"):
        fp = os.path.join(base, "backup", extra)
        print("  %-20s %s" % (extra, "OK" if os.path.exists(fp) else "MISSING"))
    print("partition files OK: %d/%d" % (n_ok, len(parts)))
    if errors:
        print("VALIDATION FAILED (%d problems)" % errors)
        sys.exit(1)
    print("BACKUP VALID")


if __name__ == "__main__":
    main()
