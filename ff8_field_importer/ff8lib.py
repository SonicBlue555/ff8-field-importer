"""Pure-Python reader for Final Fantasy VIII (PC) field data.

Formats reverse-engineered from deling (GPL-3.0, myst6re/deling):
  * .fi/.fl/.fs archive containers (LZS / LZ4 compression)
  * .ca  field cameras        (40-byte records)
  * .id  field walkmesh       (triangle list)
  * .map + .mim backgrounds   (tile list composited over a pixel atlas)

This module has no Blender dependency so it can be unit-tested with any Python.
"""
import os
import struct

# ---------------------------------------------------------------------------
# Compression
# ---------------------------------------------------------------------------

def lzs_decompress(data: bytes, max_size: int) -> bytes:
    """FF8 variant of Okumura LZSS (port of deling LZS::decompress).

    `max_size` caps the output; the decoder stops as soon as it is reached.
    """
    out = bytearray()
    text_buf = bytearray(4113)  # 4096-byte ring buffer + slack
    cur = 4078
    pos = 0
    prem = 0
    n = len(data)
    while True:
        prem >>= 1
        if (prem & 0x100) == 0:
            if pos >= n:
                break
            prem = data[pos] | 0xFF00
            pos += 1
        if pos >= n or len(out) >= max_size:
            break
        if prem & 1:
            if pos >= n:
                break
            b = data[pos]
            pos += 1
            out.append(b)
            text_buf[cur] = b
            cur = (cur + 1) & 4095
        else:
            if pos + 1 >= n:
                break
            b0 = data[pos]
            b1 = data[pos + 1]
            pos += 2
            offset = b0 | ((b1 & 0xF0) << 4)
            length = (b1 & 0xF) + 2 + offset
            i = offset
            while i <= length:
                b = text_buf[i & 4095]
                out.append(b)
                text_buf[cur] = b
                cur = (cur + 1) & 4095
                i += 1
    return bytes(out)


def lz4_decompress(data: bytes) -> bytes:
    """Standard LZ4 block decompression (FF8 stores it behind a `4ZL_` header)."""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        token = data[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                b = data[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        out += data[i:i + lit_len]
        i += lit_len
        if i >= n:
            break
        offset = data[i] | (data[i + 1] << 8)
        i += 2
        match_len = token & 0xF
        if match_len == 15:
            while True:
                b = data[i]
                i += 1
                match_len += b
                if b != 255:
                    break
        match_len += 4
        start = len(out) - offset
        for j in range(match_len):
            out.append(out[start + j])
    return bytes(out)


# ---------------------------------------------------------------------------
# .fi / .fl / .fs archive container
# ---------------------------------------------------------------------------

class FF8Archive:
    """Reads a Final Fantasy VIII archive triplet (.fl file list, .fi table, .fs blob).

    The .fl lists file paths (CRLF separated, Latin-1). The .fi holds one
    12-byte record per path: uint32 uncompressed size, uint32 position,
    uint32 compression (0=none, 1=LZS, 2=LZ4). The .fs is the blob; compressed
    entries carry a uint32 compressed-size prefix at `position`.

    Inner per-map archives are stored as entries of the outer `field` archive,
    so build one from in-memory bytes (``FF8Archive(fl, fi, fs)``) or from disk
    (``FF8Archive.from_path(base)``).
    """

    def __init__(self, fl: bytes, fi: bytes, fs: bytes = None, fs_path: str = None):
        # `fs` holds the whole blob when it lives in memory (inner per-map
        # archives); `fs_path` keeps the outer archive's 294 MB blob on disk
        # so only the needed slices are ever read.
        self.fs = fs
        self._fs_path = fs_path
        self._entries = {}   # lowercased path -> (orig path, size, pos, comp)
        self._order = []
        paths = [p.decode("latin-1") for p in fl.split(b"\r\n") if p]
        for i, p in enumerate(paths):
            size, pos, comp = struct.unpack_from("<III", fi, i * 12)
            self._entries[p.lower()] = (p, size, pos, comp)
            self._order.append(p)

    @classmethod
    def from_path(cls, base: str):
        """Load the triplet whose files are ``base.fl`` / ``base.fi`` / ``base.fs``."""
        with open(base + ".fl", "rb") as f:
            fl = f.read()
        with open(base + ".fi", "rb") as f:
            fi = f.read()
        return cls(fl, fi, None, fs_path=base + ".fs")

    def _slice(self, pos: int, n: int) -> bytes:
        if self.fs is not None:
            return self.fs[pos:pos + n]
        with open(self._fs_path, "rb") as f:
            f.seek(pos)
            return f.read(n)

    def paths(self):
        return list(self._order)

    def __len__(self):
        return len(self._order)

    def get(self, path: str):
        """Return decompressed bytes for `path` (exact / case-insensitive / suffix match)."""
        key = path.lower()
        e = self._entries.get(key)
        if e is None:
            for k, v in self._entries.items():
                if k.endswith(key):
                    e = v
                    break
        if e is None:
            return None
        _, usize, pos, comp = e
        if comp == 0:
            return self._slice(pos, usize)
        csize = struct.unpack_from("<I", self._slice(pos, 4))[0]
        payload = self._slice(pos + 4, csize)
        if comp == 2:  # `4ZL_` magic + uint32 size + LZ4 block
            if payload[:4] != b"4ZL_":
                raise ValueError("bad LZ4 header for %s" % path)
            return lz4_decompress(payload[8:])
        return lzs_decompress(payload, usize)

    def list_fields(self):
        """Sorted field base paths (`.fs` stripped) stored under FIELD\\mapdata."""
        fields = set()
        for p in self._order:
            lp = p.lower()
            if lp.endswith(".fs") and "\\field\\mapdata\\" in lp:
                base = p[:-3]
                if os.path.basename(base).lower() not in ("mapdata", "ec", "te"):
                    fields.add(base)
        return sorted(fields)

    @staticmethod
    def list_field_bases(data_dir: str):
        """Field base paths from `field.fl` alone — never loads the 294 MB
        `field.fs`, so listing is instant and safe to call from UI code."""
        with open(os.path.join(data_dir, "field.fl"), "rb") as f:
            fl = f.read()
        fields = set()
        for p in fl.split(b"\r\n"):
            if not p:
                continue
            path = p.decode("latin-1")
            if path.lower().endswith(".fs") and "\\field\\mapdata\\" in path.lower():
                base = path[:-3]
                if os.path.basename(base).lower() not in ("mapdata", "ec", "te"):
                    fields.add(base)
        return sorted(fields)

    def open_field(self, field):
        """Open an inner field archive. `field` is a base path or a bare name."""
        fl = self.get(field + ".fl")
        fi = self.get(field + ".fi")
        fs = self.get(field + ".fs")
        if fl is None or fi is None or fs is None:
            return None
        return FF8Archive(fl, fi, fs)


# ---------------------------------------------------------------------------
# .ca  field cameras
# ---------------------------------------------------------------------------

def parse_cameras(data: bytes):
    """Parse a .ca file into a list of camera dicts.

    Each 40-byte record: 3 axis vectors (int16 x,y,z, ~1/4096 scale), int16 pad,
    3 int32 position, int32 blank, uint16 zoom, uint16 pad. Only the first 38
    bytes of each record are meaningful (deling copies 38).
    """
    cameras = []
    if len(data) != 38 and len(data) % 40 != 0:
        return cameras
    count = len(data) // 40 + (1 if len(data) % 40 >= 38 else 0)
    for i in range(count):
        off = i * 40
        if off + 38 > len(data):
            break
        ax, ay, az = struct.unpack_from("<3h", data, off)       # camera_axis[0]
        bx, by, bz = struct.unpack_from("<3h", data, off + 6)   # camera_axis[1]
        cx, cy, cz = struct.unpack_from("<3h", data, off + 12)  # camera_axis[2]
        px, py, pz = struct.unpack_from("<3i", data, off + 20)  # camera_position
        zoom = struct.unpack_from("<H", data, off + 36)[0]
        cameras.append({
            "axis": ((ax, ay, az), (bx, by, bz), (cx, cy, cz)),
            "pos": (px, py, pz),
            "zoom": zoom,
        })
    return cameras


# Game coordinates are arbitrary units (int16); the game's own scale is
# unknown. Across all 894 fields the walkmesh spans a median of 1.0 scene
# unit and a max of 16 (the biggest maps use the full int16 range). Treating
# one scene unit as 10 m makes a typical field ~10 m and the largest ~160 m,
# which matches real field sizes; adjust if a different feel is preferred.
# shortcut: guessed scale, no ground truth in the files; change here if wrong
SCENE_SCALE = 10.0

def _normalize(v):
    x, y, z = v
    n = (x * x + y * y + z * z) ** 0.5
    if n == 0:
        return (0.0, 0.0, 0.0)
    return (x / n, y / n, z / n)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def camera_world_matrix(cam):
    """Blender matrix_world (row-major 4x4) for a .ca camera record.

    Replicates deling's WalkmeshGLWidget::gameViewMatrix: axis[1] and the Y
    position are negated, the view basis is built with lookAt(eye, eye+axisZ,
    axisY), and the camera's world transform is the inverse of that view.
    """
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = cam["axis"]
    px, py, pz = cam["pos"]

    # deling gameViewMatrix axes (Y of axis[1] and of position negated)
    axis_x = (ax / 4096.0, ay / 4096.0, az / 4096.0)
    axis_y = (-bx / 4096.0, -by / 4096.0, -bz / 4096.0)
    axis_z = (cx / 4096.0, cy / 4096.0, cz / 4096.0)
    # Position gets the scene scale; the axes are directions and stay unit-length.
    pos = (px * SCENE_SCALE / 4096.0, -py * SCENE_SCALE / 4096.0, pz * SCENE_SCALE / 4096.0)

    # deling's gameViewMatrix: eye = -N*pos where N's COLUMNS are the three
    # axis vectors, i.e. eye[i] = -dot(pos, (axis_x[i], axis_y[i], axis_z[i])).
    # The stored position is the view matrix's translation column, not the
    # world position; dotting with whole axis vectors instead would transpose
    # N and throw the camera far outside the field.
    eye = tuple(-_dot(pos, (axis_x[i], axis_y[i], axis_z[i])) for i in range(3))
    up = axis_y

    # lookAt basis: forward = eye -> center (center = eye + axisZ)
    f = _normalize(axis_z)
    s = _normalize(_cross(f, up))
    u = _cross(s, f)

    # Blender camera looks down local -Z, local +Y up, local +X right.
    return [
        [s[0], u[0], -f[0], eye[0]],
        [s[1], u[1], -f[1], eye[1]],
        [s[2], u[2], -f[2], eye[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]


# ---------------------------------------------------------------------------
# .id  field walkmesh
# ---------------------------------------------------------------------------

def parse_walkmesh(data: bytes):
    """Parse a .id walkmesh into a list of triangles.

    Layout: uint32 triangle count, then 24 bytes/triangle (3 vertices of
    int16 x,y,z + int16 pad), then 6 bytes/triangle of access data.
    Returns a list of ((x,y,z),(x,y,z),(x,y,z)) in raw int16 units.
    """
    if len(data) < 4:
        return []
    (count,) = struct.unpack_from("<I", data, 0)
    tris = []
    off = 4
    for _ in range(count):
        if off + 24 > len(data):
            break
        v = []
        for k in range(3):
            x, y, z = struct.unpack_from("<3h", data, off + k * 8)
            v.append((x, y, z))
        tris.append(tuple(v))
        off += 24
    return tris


# ---------------------------------------------------------------------------
# .map + .mim  backgrounds
# ---------------------------------------------------------------------------

def _ps_color(value):
    """PS 5-5-5 color -> (r, g, b) 8-bit (port of deling FF8Color::fromPsColor)."""
    r = value & 31
    g = (value >> 5) & 31
    b = (value >> 10) & 31
    return ((r << 3) + (r >> 2), (g << 3) + (g >> 2), (b << 3) + (b >> 2))


def _parse_tiles(map_data, map_type, size_of_tile):
    """Parse the tile list from a .map buffer. Returns (tiles, map_type).

    map_type is one of "new" (Tile2/16b), "old" (Tile1/16b) or "old_short"
    (Tile1/14b). Mirrors deling BackgroundFile::parseTiles including the
    blendType>=60 re-parse hack.
    """
    tiles = []
    pos = 0
    n = len(map_data)
    while pos + size_of_tile <= n:
        if map_type == "new":
            x, y = struct.unpack_from("<hh", map_data, pos)
            z = struct.unpack_from("<H", map_data, pos + 4)[0]
            tex_raw, pal_raw = struct.unpack_from("<HH", map_data, pos + 6)
            src_x, src_y = struct.unpack_from("<BB", map_data, pos + 10)
            layer_id = map_data[pos + 12]
            blend_type = map_data[pos + 13]
            parameter = map_data[pos + 14]
            state = map_data[pos + 15]
            if blend_type >= 60:
                # misdetected: the map is actually old-format (deling HACK)
                return _parse_tiles(map_data, "old", size_of_tile)
        else:
            x, y = struct.unpack_from("<hh", map_data, pos)
            src_x, src_y = struct.unpack_from("<HH", map_data, pos + 4)
            z = struct.unpack_from("<H", map_data, pos + 8)[0]
            tex_raw, pal_raw = struct.unpack_from("<HH", map_data, pos + 10)
            if size_of_tile >= 16:
                parameter = map_data[pos + 14]
                state = map_data[pos + 15]
            else:
                parameter = 255
                state = 0
            layer_id = 0

        if x == 0x7FFF:
            break

        depth = (tex_raw >> 7) & 3
        blend = (tex_raw >> 5) & 3
        draw = (tex_raw >> 4) & 1
        tex_id = tex_raw & 0xF
        pal_id = (pal_raw >> 6) & 0xF
        if map_type == "new":
            blend_type_final = blend_type
        else:
            blend_type_final = 1 if (blend & 1) else 4

        tiles.append({
            "x": x, "y": y, "z": z,
            "tex_id": tex_id, "depth": depth, "draw": draw,
            "pal_id": pal_id, "src_x": src_x, "src_y": src_y,
            "layer_id": layer_id, "blend_type": blend_type_final,
            "parameter": parameter, "state": state,
        })
        pos += size_of_tile
    return tiles


def background_states(map_data: bytes, n_cams: int):
    """States to composite as separate background images, in camera order.

    Parameter 0 stacks per-state content; two kinds of fields use it (surveyed
    over all 897 fields):

    * scene variants - no ungated parameter-255 tiles, each state redraws the
      whole scene (bgroom_1 classroom/reception, epwork3 two room views).
      One image per state, camera i shows state i.
    * cosmetic effect frames - a parameter-255 base scene plus states that all
      carry (nearly) the same tile count: rain, glows, flickering lights (the
      states are animation frames the game cycles via field script, e.g.
      ehnoki1's rain over one wall). One image: base plus the first state.

    Old-format maps and single-state maps yield [0].
    """
    term = map_data.rfind(b"\xff\x7f")
    if term < 0:
        return [0]
    size_of_tile = len(map_data) - term
    if size_of_tile != 16:
        return [0]
    counts = {}
    has_base = False
    for off in range(0, term, size_of_tile):
        param = map_data[off + 14]
        if param == 255:
            has_base = True
        elif param == 0:
            state = map_data[off + 15]
            counts[state] = counts.get(state, 0) + 1
    if len(counts) < 2:
        return [0]
    states = sorted(counts)
    uniform = max(counts.values()) <= 1.05 * min(counts.values())
    if has_base and uniform:
        return [states[0]]
    return states[:max(n_cams, 1)]


def composite_background(map_data: bytes, mim_data: bytes, only_state: int = 0):
    """Composite a .map + .mim pair into an RGBA image.

    Returns (width, height, bytearray) with width*height*4 bytes (R,G,B,A).
    Mirrors deling BackgroundFile::background()/toImage()/drawTile(): all tiles
    are drawn in Z order (4096-Z ascending), color 0 is transparent, and the
    canvas starts opaque black.

    Only one background variant per call: tiles of parameter 0 whose state is
    not `only_state` are skipped so variants never overlap. Other parameter
    groups draw at state 0 only — deling's default active set enables every
    parameter at state 0 (`openParameters`), and that is what its preview (and
    the game's look) shows; e.g. bccent_1's whole scene lives in parameter 1.
    Parameter 255 is ungated and always drawn (old-format maps).

    The canvas is deling's full tile extent (map origin at pixel (left, top)),
    which is what the reference rips are: bgroom_1.png 320x224, bchtl_1.png
    384x304. Each field's canvas keeps its own native size; the scene render
    resolution is matched to it on import.
    """
    mim_size = len(mim_data)
    if mim_size == 438272:
        map_type, pal_offset, src_y_width = "new", 4096, 1664
    elif mim_size == 401408:
        map_type, pal_offset, src_y_width = "old", 0, 1536
    else:
        raise ValueError("unexpected .mim size %d" % mim_size)

    term = map_data.rfind(b"\xff\x7f")
    if term < 0:
        raise ValueError("no tile terminator in .map")
    size_of_tile = len(map_data) - term
    if size_of_tile not in (14, 16):
        raise ValueError("invalid tile size %d" % size_of_tile)
    if size_of_tile == 14:
        map_type = "old_short"

    tiles = _parse_tiles(map_data, map_type, size_of_tile)

    # Bounds (|X|,|Y| < 1000 only), deling openParameters()
    left = right = top = bottom = 0
    for t in tiles:
        x, y = t["x"], t["y"]
        if abs(x) < 1000 and abs(y) < 1000:
            if x >= 0:
                right = max(right, x)
            else:
                left = max(left, -x)
            if y >= 0:
                bottom = max(bottom, y)
            else:
                top = max(top, -y)

    width, height = left + right + 16, top + bottom + 16
    ox, oy = left, top
    pixels = bytearray(b"\x00\x00\x00\xff" * (width * height))  # opaque black

    def set_pixel(col, row, color, blend_type, force_black):
        if not (0 <= col < width and 0 <= row < height):
            return
        index = row * width + col
        if not force_black and color == 0:
            return  # transparent: keep what's there
        if force_black:
            r = g = b = 0
        else:
            r, g, b = _ps_color(color)
        o = index * 4
        if blend_type == 4:
            pixels[o] = r
            pixels[o + 1] = g
            pixels[o + 2] = b
            return
        r0, g0, b0 = pixels[o], pixels[o + 1], pixels[o + 2]
        if blend_type == 0:
            r = (r0 + r) // 2
            g = (g0 + r) // 2   # deling quirk: blends with red channel
            b = (b0 + r) // 2
        elif blend_type == 1:
            r = min(255, r0 + r)
            g = min(255, g0 + g)
            b = min(255, b0 + b)
        elif blend_type == 2:
            r = max(0, r0 - r)
            g = max(0, g0 - g)
            b = max(0, b0 - b)
        elif blend_type == 3:
            r = min(255, r0 + int(0.25 * r))
            g = min(255, g0 + int(0.25 * g))
            b = min(255, b0 + int(0.25 * b))
        pixels[o] = r
        pixels[o + 1] = g
        pixels[o + 2] = b

    # Z order: QMultiMap keyed by (4096 - Z) as uint16, ascending, stable.
    order = sorted(range(len(tiles)), key=lambda i: (4096 - tiles[i]["z"]) & 0xFFFF)

    for ti in order:
        t = tiles[ti]
        # deling's default: parameter 0 draws the requested variant state,
        # every other parameter group draws state 0, 255 always draws.
        want = only_state if t["parameter"] == 0 else 0
        if t["parameter"] != 255 and t["state"] != want:
            continue
        base_x = ox + t["x"]
        pal_start = pal_offset + t["pal_id"] * 512
        pos = pal_offset + 8192 + t["tex_id"] * 128 + t["src_y"] * src_y_width
        x = 0
        y = (oy + t["y"]) * width
        force_black = not t["draw"]
        depth = t["depth"]
        blend_type = t["blend_type"]
        src_x = t["src_x"]
        syw = src_y_width

        if depth == 2:
            pos += src_x * 2
            syw //= 2
            i = 0
            while i < syw * 16:
                color = struct.unpack_from("<H", mim_data, pos + i * 2)[0]
                set_pixel(base_x + x, y // width, color, blend_type, force_black)
                if x == 15:
                    x = 0
                    i += syw - 16
                    y += width
                else:
                    x += 1
                i += 1
        elif depth == 1:
            pos += src_x
            i = 0
            while i < syw * 16:
                idx = mim_data[pos + i]
                color = struct.unpack_from("<H", mim_data, pal_start + idx * 2)[0]
                set_pixel(base_x + x, y // width, color, blend_type, force_black)
                if x == 15:
                    x = 0
                    i += syw - 16
                    y += width
                else:
                    x += 1
                i += 1
        else:  # depth == 0, 4bpp
            pos += src_x // 2
            i = 0
            while i < syw * 16:
                idx = mim_data[pos + i]
                color = struct.unpack_from("<H", mim_data, pal_start + (idx & 0xF) * 2)[0]
                set_pixel(base_x + x, y // width, color, blend_type, force_black)
                x += 1
                color = struct.unpack_from("<H", mim_data, pal_start + (idx >> 4) * 2)[0]
                set_pixel(base_x + x, y // width, color, blend_type, force_black)
                if x == 15:
                    x = 0
                    i += syw - 8
                    y += width
                else:
                    x += 1
                i += 1

    return width, height, pixels