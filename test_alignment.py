"""Headless alignment check: the imported camera must project the walkmesh onto
the background exactly like deling does.

For every walkmesh vertex, compares deling's gameViewMatrix + gameProjectionMatrix
(ported straight from WalkmeshGLWidget.cpp) plus deling's 1:1-centred canvas
mapping (drawBackground) against Blender's world_to_camera_view through the
imported camera. Agreement IS the walkmesh/background alignment deling shows.

    blender.exe --background --python test_alignment.py [-- DataDir]
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# Drop the auto-enabled installed copy so we test THIS checkout, not %APPDATA%
for _k in list(sys.modules):
    if _k.startswith("ff8_field_importer"):
        del sys.modules[_k]

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

import ff8_field_importer as ff8
from ff8_field_importer import ff8lib
import testdata

bpy.ops.wm.read_factory_settings(use_empty=True)
ff8.register()

# Test-only game path; the add-on itself ships with no default folder.
_argv = testdata.after_dashdash()
GAME_DATA = testdata.data_dir(_argv[0] if _argv else None)
# No add-on preference change in a headless run: point the operator at the folder.
ff8._get_data_dir = lambda context: GAME_DATA
SCREEN_W, SCREEN_H = 320.0, 224.0


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def norm(a):
    n = math.sqrt(dot(a, a))
    return tuple(v / n for v in a)


def deling_canvas_px(cam, v, cw, ch):
    """Deling's pipeline in image-pixel coords (origin top-left):
    gameViewMatrix -> gameProjectionMatrix (320x224) -> 1:1 centred canvas.
    None when the vertex is behind the game camera."""
    (a0, a1, a2) = cam["axis"]
    u = tuple(c / 4096.0 for c in a0)
    up = tuple(-c / 4096.0 for c in a1)
    w = tuple(c / 4096.0 for c in a2)
    p = (cam["pos"][0] / 4096.0, -cam["pos"][1] / 4096.0, cam["pos"][2] / 4096.0)
    # deling: tx = -(posX*axis0.x + posY*(-axis1.x) + posZ*axis2.x), etc.
    eye = tuple(-(p[0] * u[i] + p[1] * up[i] + p[2] * w[i]) for i in range(3))
    f = norm(w)
    s = norm(cross(f, up))
    uu = cross(s, f)
    d = tuple(v[i] - eye[i] for i in range(3))
    depth = dot(f, d)
    if depth <= 1e-6:
        return None
    tan_y = 112.0 / cam["zoom"]           # tan(fovy/2), deling computeFov
    tan_x = tan_y * SCREEN_W / SCREEN_H   # deling gameProjectionMatrix aspect
    ndc_x = dot(s, d) / depth / tan_x
    ndc_y = dot(uu, d) / depth / tan_y
    sx = (ndc_x + 1.0) * 0.5 * SCREEN_W   # game-screen px, origin top-left
    sy = (1.0 - ndc_y) * 0.5 * SCREEN_H
    # deling drawBackground: canvas centred 1:1 on the screen
    return (sx + (cw - SCREEN_W) * 0.5, sy + (ch - SCREEN_H) * 0.5)


archive = ff8lib.FF8Archive.from_path(os.path.join(GAME_DATA, "field"))
S = ff8lib.SCENE_SCALE
ok = True

for field in ("bgroom1a", "bchtl1a"):
    r = bpy.ops.import_scene.ff8_field("EXEC_DEFAULT", field_name=field)
    assert r == {"FINISHED"}
    scene = bpy.context.scene
    walk = next(o for o in scene.objects if o.type == "MESH" and "walkmesh" in o.name)
    cams = sorted((o for o in scene.objects
                   if o.type == "CAMERA" and o.name.startswith(f"FF8_{field}")),
                  key=lambda o: o.name)
    cw, ch = scene.render.resolution_x, scene.render.resolution_y

    base = next(b for b in archive.list_fields()
                if os.path.basename(b).lower() == field)
    inner = archive.open_field(base)
    ca = next(inner.get(p) for p in inner.paths() if p.lower().endswith(".ca"))
    raw_cams = ff8lib.parse_cameras(ca)
    assert len(raw_cams) == len(cams), "camera count mismatch"

    verts = [tuple(v.co) for v in walk.data.vertices]
    for ci, (cobj, raw) in enumerate(zip(cams, raw_cams)):
        worst, n = 0.0, 0
        for co in verts:
            dp = deling_canvas_px(raw, tuple(c / S for c in co), cw, ch)
            if dp is None:
                continue
            if not (0 <= dp[0] <= cw and 0 <= dp[1] <= ch):
                continue  # outside the canvas: no background there to align to
            x01, y01, zdep = world_to_camera_view(scene, cobj, Vector(co))
            if zdep <= 0:
                continue
            bp = (x01 * cw, (1.0 - y01) * ch)
            worst = max(worst, abs(bp[0] - dp[0]), abs(bp[1] - dp[1]))
            n += 1
        status = "OK" if worst < 0.05 else "FAIL"
        ok = ok and worst < 0.05
        print(f"{field} cam{ci}: {n} verts, worst projection diff {worst:.4f} px  [{status}]")

ff8.unregister()
print("ALIGNMENT", "PASSED" if ok else "FAILED")
assert ok