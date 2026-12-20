"""Dump the composited background of a field as a PNG for visual inspection.

    python dump_bg.py [DataDir] [field-basename] [out.png]
"""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ff8_field_importer"))
import ff8lib
import testdata


def write_png(path, width, height, rgba):
    """Minimal RGBA PNG writer (no deps beyond zlib)."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter: none
        row = rgba[y * width * 4:(y + 1) * width * 4]
        raw += row
        # flip: Blender/image conventions put row 0 at bottom in ff8lib output
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def main():
    argv = sys.argv[1:]
    data_dir = testdata.data_dir(argv[0] if len(argv) > 0 else None)
    field = argv[1] if len(argv) > 1 else "bccent12"
    out = argv[2] if len(argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "bg_dump.png")

    archive = ff8lib.FF8Archive.from_path(os.path.join(data_dir, "field"))
    base = next(b for b in archive.list_fields() if os.path.basename(b).lower() == field.lower())
    inner = archive.open_field(base)

    def comp(ext):
        for p in inner.paths():
            if p.lower().endswith(ext):
                return inner.get(p)

    w, h, pix = ff8lib.composite_background(comp(".map"), comp(".mim"))
    # deling writes rows top-first (QImage scanline 0 = top); keep that order
    write_png(out, w, h, pix)
    print(f"wrote {out} ({w}x{h})")


if __name__ == "__main__":
    main()