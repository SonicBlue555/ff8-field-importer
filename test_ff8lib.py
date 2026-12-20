"""Self-checks for ff8lib against the real FF8 game archives.

Run with any Python 3 (no Blender needed):
    python test_ff8lib.py [path-to-Data-dir]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "ff8_field_importer"))
import ff8lib
import testdata


def approx(a, b, tol=1e-3):
    return abs(a - b) <= tol


def main():
    data_dir = testdata.data_dir(sys.argv[1] if len(sys.argv) > 1 else None)
    archive = ff8lib.FF8Archive.from_path(os.path.join(data_dir, "field"))
    print("outer archive entries:", len(archive))

    # --- find a field that has camera + walkmesh + background ----------------
    field_base = None
    for base in archive.list_fields():
        inner = archive.open_field(base)
        if inner is None:
            continue
        names = {os.path.splitext(os.path.basename(p))[1].lower()
                 for p in inner.paths()}
        if {".ca", ".id", ".map", ".mim"} <= names:
            field_base = base
            break
    assert field_base, "no suitable field found"
    print("test field:", field_base)

    inner = archive.open_field(field_base)

    def comp(ext):
        for p in inner.paths():
            if p.lower().endswith(ext):
                return inner.get(p)
        return None

    # --- cameras -------------------------------------------------------------
    ca = comp(".ca")
    cams = ff8lib.parse_cameras(ca)
    assert cams, "no cameras parsed"
    print("cameras:", len(cams))
    for ci, c in enumerate(cams):
        for a in c["axis"]:
            n = sum(v * v for v in a) ** 0.5
            assert approx(n, 4096, 30), f"cam {ci} axis not unit: {n}"
        m = ff8lib.camera_world_matrix(c)
        # rotation part orthonormal + det = 1
        r = [row[:3] for row in m[:3]]
        for oi in range(3):
            for oj in range(3):
                d = sum(r[k][oi] * r[k][oj] for k in range(3))
                assert approx(d, 1 if oi == oj else 0, 0.05), f"cam {ci} not orthonormal"
        det = (r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1])
               - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
               + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0]))
        assert approx(det, 1, 0.05), f"cam {ci} det={det}"
        eye = (m[0][3], m[1][3], m[2][3])
        # The eye must replicate deling's gameViewMatrix exactly (straight from
        # WalkmeshGLWidget.cpp): tx = -(posX*axis0.x + posY*(-axis1.x) +
        # posZ*axis2.x), and alike for ty/tz — component-wise dot products
        # against the axis matrix COLUMNS, not against the axis vectors.
        (a0, a1, a2) = c["axis"]
        p = (c["pos"][0] / 4096.0, -c["pos"][1] / 4096.0, c["pos"][2] / 4096.0)
        for j in range(3):
            want = -ff8lib.SCENE_SCALE * (p[0] * a0[j] - p[1] * a1[j] + p[2] * a2[j]) / 4096.0
            assert approx(eye[j], want, 0.01), f"cam {ci} eye[{j}]={eye[j]} != deling {want}"
        print(f"  cam {ci}: pos={c['pos']} zoom={c['zoom']} eye=({eye[0]:.2f},{eye[1]:.2f},{eye[2]:.2f})")

    # --- walkmesh ------------------------------------------------------------
    idata = comp(".id")
    tris = ff8lib.parse_walkmesh(idata)
    import struct
    (count,) = struct.unpack_from("<I", idata, 0)
    assert count == len(tris), f"triangle count {count} != parsed {len(tris)}"
    assert count > 0, "empty walkmesh"
    xs = [v[0] for t in tris for v in t]
    zs = [v[2] for t in tris for v in t]
    print(f"walkmesh: {count} triangles, x range [{min(xs)},{max(xs)}], z(height) range [{min(zs)},{max(zs)}]")

    # --- background ----------------------------------------------------------
    map_data = comp(".map")
    mim = comp(".mim")
    print("mim size:", len(mim))
    w, h, pix = ff8lib.composite_background(map_data, mim)
    assert w > 0 and h > 0 and len(pix) == w * h * 4
    # not entirely black
    nonblack = sum(1 for i in range(0, len(pix), 4) if pix[i] or pix[i + 1] or pix[i + 2])
    print(f"background: {w}x{h}, non-black pixels: {nonblack}/{w*h} ({100*nonblack//(w*h)}%)")
    assert nonblack > w * h * 0.05, "background looks empty"

    # --- background variants (parameter 0 states) -------------------------------
    # bgroom1a stacks two background variants (parameter 0, states 0/1) in the
    # same cells plus prop/light overlays (other parameters). deling's default
    # active set enables every parameter at state 0, so the state-0 composite
    # must equal a map stripped to state-0 tiles (plus ungated 255s), and the
    # state-1 composite must equal a map stripped to parameter-0/state-1 plus
    # the other parameters' state-0 tiles. Other states must not leak in.
    bg_base = next((b for b in archive.list_fields()
                    if os.path.basename(b).lower() == "bgroom1a"), None)
    assert bg_base, "bgroom1a not found"
    inner2 = archive.open_field(bg_base)

    def comp2(ext):
        for p in inner2.paths():
            if p.lower().endswith(ext):
                return inner2.get(p)

    m_full = comp2(".map")
    mim2 = comp2(".mim")
    term = m_full.rfind(b"\xff\x7f")
    tsz = len(m_full) - term
    assert tsz == 16, "expected new-format 16-byte tiles"
    assert ff8lib.background_states(m_full, 2) == [0, 1], "bgroom1a variant states"
    def strip(state):
        """The tile bytes deling's default would draw for this variant state."""
        out = bytearray()
        for off in range(0, term, tsz):
            tile = m_full[off:off + tsz]
            param, st = tile[14], tile[15]
            if (param == 255 or (param != 0 and st == 0)
                    or (param == 0 and st == state)):
                out += tile
        return out + m_full[term:]

    def drawn(data, state):
        """Tile fields the compositor would paint for this variant state."""
        term_ = data.rfind(b"\xff\x7f")
        res = []
        for t in ff8lib._parse_tiles(data, "new", len(data) - term_):
            want = state if t["parameter"] == 0 else 0
            if t["parameter"] != 255 and t["state"] != want:
                continue
            res.append(tuple(sorted(t.items())))
        return res

    dropped = drawn_ov = hidden = 0
    for off in range(0, term, tsz):
        tile = m_full[off:off + tsz]
        param, st = tile[14], tile[15]
        if param == 0 and st != 0:
            dropped += 1           # second variant, skipped by the state-0 draw
        elif 0 < param != 255:
            drawn_ov += st == 0    # overlay tiles, drawn at state 0
            hidden += st != 0      # overlay states >0, never drawn
    assert dropped > 0, "bgroom1a has no second variant — test invalid"
    assert drawn_ov > 0, "bgroom1a has no overlay tiles — test invalid"
    # The drawn tile set of the full map must equal the stripped map's, per
    # state: no other-state tiles leak in, overlays are drawn. (Canvas bounds
    # come from ALL tiles, so a stripped map's pixels are not comparable.)
    for state in (0, 1):
        assert drawn(m_full, state) == drawn(bytes(strip(state)), state), \
            f"tile leak in state {state}"
    w1, h1, p1 = ff8lib.composite_background(m_full, mim2)
    w3, h3, p3 = ff8lib.composite_background(m_full, mim2, only_state=1)
    assert (w1, h1) == (w3, h3) and p1 != p3, "variant states composite identically"
    print(f"variants: {drawn_ov} overlay tiles drawn, {dropped} other-variant "
          f"tiles skipped, {hidden} hidden overlay states skipped, variants "
          f"differ ({w1}x{h1})")

    # --- regression: scene living outside parameter 0 ---------------------------
    # bccent_1's whole scene is in parameter 1 (parameter 0 holds only a door),
    # like dotown_3/eproad2/glstaup3/tmkobo1/tmkobo2. Drawing only parameter 0
    # used to give a black frame; deling's default (every parameter at state 0)
    # is what the game and deling show.
    for name in ("bccent_1", "dotown_3"):
        b = next((bb for bb in archive.list_fields()
                  if os.path.basename(bb).lower() == name), None)
        assert b, f"{name} not found"
        inner5 = archive.open_field(b)
        m5 = next(inner5.get(p) for p in inner5.paths()
                  if p.lower().endswith(".map"))
        mi5 = next(inner5.get(p) for p in inner5.paths()
                   if p.lower().endswith(".mim"))
        w5, h5, p5 = ff8lib.composite_background(m5, mi5)
        lit = sum(1 for i in range(0, len(p5), 4)
                  if p5[i] > 8 or p5[i + 1] > 8 or p5[i + 2] > 8)
        assert lit > w5 * h5 * 0.5, f"{name} composite looks black"
    print("regression: non-parameter-0 scenes composite with content")

    # --- variant vs cosmetic classification -------------------------------------
    # bcmin11a: 255 base + 13 equal-size parameter-0 states (effect frames)
    # -> one image. feroad1: base + states of very different size (scene
    # views) -> one image per camera.
    for name, cams, want in (("bcmin11a", 1, [0]), ("feroad1", 2, [0, 1])):
        b = next((b for b in archive.list_fields()
                  if os.path.basename(b).lower() == name), None)
        assert b, f"{name} not found"
        inner3 = archive.open_field(b)
        m3 = next(inner3.get(p) for p in inner3.paths()
                  if p.lower().endswith(".map"))
        got = ff8lib.background_states(m3, cams)
        assert got == want, f"{name}: expected {want}, got {got}"
    print("classification: cosmetic frames -> 1 image, variants -> per camera")

    # --- full extent canvas ---------------------------------------------------
    # Composites are deling's full tile-extent canvas (what the reference rips
    # are: bgroom_1.png 320x224, bchtl_1.png 384x304), not a cropped screen
    # window: bcmin11a's canvas is 368x224, epwork3's 448x272, bgroom1a's
    # 320x224 (its origin happens to be centered).
    for name, full in (("bcmin11a", (368, 224)), ("epwork3", (448, 272)),
                       ("bgroom1a", (320, 224))):
        b = next((b for b in archive.list_fields()
                  if os.path.basename(b).lower() == name), None)
        assert b, f"{name} not found"
        inner4 = archive.open_field(b)
        m4 = next(inner4.get(p) for p in inner4.paths()
                  if p.lower().endswith(".map"))
        mi4 = next(inner4.get(p) for p in inner4.paths()
                   if p.lower().endswith(".mim"))
        assert ff8lib.composite_background(m4, mi4)[0:2] == full, name
    print("canvas: full tile extent per field (native sizes kept)")

    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()