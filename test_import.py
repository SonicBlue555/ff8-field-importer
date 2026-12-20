"""Headless Blender test: import a real FF8 field and render it to a PNG.

Run with:
    blender.exe --background --python test_import.py -- [DataDir] [field]
"""
import os
import sys

PROJECT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT)
# Drop the auto-enabled installed copy so we test THIS checkout, not %APPDATA%
for _k in list(sys.modules):
    if _k.startswith("ff8_field_importer"):
        del sys.modules[_k]

import bpy  # noqa: E402
import ff8_field_importer as ff8  # noqa: E402
import testdata  # noqa: E402

OUT = os.path.join(PROJECT, "render_test.png")


def pick_field(data_dir):
    archive = ff8.ff8lib.FF8Archive.from_path(os.path.join(data_dir, "field"))
    for base in archive.list_fields():
        inner = archive.open_field(base)
        if inner is None:
            continue
        names = {os.path.splitext(os.path.basename(p))[1].lower() for p in inner.paths()}
        if {".ca", ".id", ".map", ".mim"} <= names:
            return os.path.basename(base)
    return None


def main():
    argv = testdata.after_dashdash()
    data_dir = testdata.data_dir(argv[0] if len(argv) > 0 else None)
    field = argv[1] if len(argv) > 1 else pick_field(data_dir)
    print("=== importing field:", field, "from", data_dir)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    result = ff8.import_field(bpy.context, data_dir, field)
    print("=== import result:", result)

    for obj in bpy.context.scene.objects:
        print(f"  {obj.name:30s} {obj.type:8s} loc=({obj.location.x:.2f},{obj.location.y:.2f},{obj.location.z:.2f})")

    # Light it so a render isn't pure black
    light_data = bpy.data.lights.new("Sun", "SUN")
    light_data.energy = 3.0
    light_obj = bpy.data.objects.new("Sun", light_data)
    bpy.context.scene.collection.objects.link(light_obj)

    cams = [o for o in bpy.context.scene.objects if o.type == "CAMERA"]
    scene = bpy.context.scene
    if cams:
        scene.camera = cams[0]

    scene.render.resolution_x = 640
    scene.render.resolution_y = 448
    scene.render.filepath = OUT

    rendered = False
    for engine in ("BLENDER_EEVEE", "BLENDER_WORKBENCH"):
        try:
            scene.render.engine = engine
            bpy.ops.render.render(write_still=True)
            print("=== rendered with", engine, "->", OUT)
            rendered = True
            break
        except Exception as e:
            print("=== engine", engine, "failed:", e)
    if not rendered:
        print("=== RENDER FAILED")


if __name__ == "__main__":
    main()