"""Headless check: register the add-on, run the import operator, unregister.

    blender.exe --background --python test_operator.py [-- DataDir]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# Drop the auto-enabled installed copy so we test THIS checkout, not %APPDATA%
for _k in list(sys.modules):
    if _k.startswith("ff8_field_importer"):
        del sys.modules[_k]

import bpy
import ff8_field_importer as ff8
import testdata

bpy.ops.wm.read_factory_settings(use_empty=True)
ff8.register()

# Test-only game path; the add-on itself ships with no default folder.
_argv = testdata.after_dashdash()
GAME_DATA = testdata.data_dir(_argv[0] if _argv else None)
# No add-on preference change in a headless run: point the operator at the folder.
ff8._get_data_dir = lambda context: GAME_DATA

# Enum callback must work (this is what builds the Field dropdown)
items = ff8._scan_fields(GAME_DATA)
assert len(items) > 50, f"field list too small: {len(items)}"
print("fields found:", len(items), "first:", items[0][0])

# The dropdown shows the in-game place name next to the internal name.
labels = {i[0]: i[1] for i in items}
assert labels.get("bccent_1") == "bccent_1 — Balamb - Town Square", labels.get("bccent_1")
assert labels.get("bchtl1a") == "bchtl1a — Balamb Hotel", labels.get("bchtl1a")
# Fields the reference table doesn't cover fall back to the bare name.
assert labels.get("bccent12") == "bccent12", labels.get("bccent12")
print("named fields:", labels["bccent_1"], "|", labels["bchtl1a"], "| fallback:", labels["bccent12"])

# The search box filters the dropdown by internal OR place name.
NS = type("NS", (), {"search": ""})
all_items = ff8._field_items(NS, bpy.context)
NS.search = "balamb"
balamb = ff8._field_items(NS, bpy.context)
assert balamb and len(balamb) < len(all_items), "search did not shrink the list"
assert all("balamb" in (i[0] + i[1]).lower() for i in balamb)
assert any(i[0] == "bccent_1" for i in balamb), "bccent_1 missing from 'balamb' results"
# The search also understands the in-game map ID, bare or zero-padded.
NS.search = "0102"
assert any(i[0] == "bccent_1" for i in ff8._field_items(NS, bpy.context)), "ID search '0102'"
NS.search = "102"
assert any(i[0] == "bccent_1" for i in ff8._field_items(NS, bpy.context)), "ID search '102'"
NS.search = "zzz-no-such-field"
assert ff8._field_items(NS, bpy.context)[0][0] == "none", "empty filter should show a placeholder"
NS.search = ""
print("search filter:", len(all_items), "->", len(balamb), "for 'balamb', ID search OK")

# Second call must be a cache hit (the old code re-read the 294 MB field.fs
# on every redraw and hung Blender)
import time
t0 = time.time()
ff8._scan_fields(GAME_DATA)
ff8._scan_fields(GAME_DATA)
assert time.time() - t0 < 0.05, "field list is not cached"

result = bpy.ops.import_scene.ff8_field("EXEC_DEFAULT", field_name="bccent12")
print("operator result:", result)
assert result == {"FINISHED"}

names = sorted(o.name for o in bpy.context.scene.objects)
print("objects:", names)
assert any("cam" in n for n in names)
assert any("walkmesh" in n for n in names)

cam = next(o for o in bpy.context.scene.objects if o.type == "CAMERA")
cards = [o for o in bpy.context.scene.objects
         if o.type == "MESH" and o.parent == cam]
assert len(cards) == 1, f"expected 1 backdrop card on the camera, got {len(cards)}"
card = cards[0]
assert card.location.z < 0, "backdrop card is not in front of the camera"
tex = next(n for n in card.data.materials[0].node_tree.nodes
           if n.type == "TEX_IMAGE")
assert tex.image is not None and tex.image.has_data, "card has no image"
print("backdrop card:", card.name, "image:", tex.image.name,
      "size:", tuple(tex.image.size))

# Cameras, walkmesh and cards live in their own collections for the outliner.
walk = bpy.data.objects.get("FF8_bccent12_walkmesh")
assert walk is not None and walk.get("ff8_walkmesh"), "walkmesh not tagged"
for cname, tag in (("FF8_bccent12 Cameras", "CAMERA"),
                   ("FF8_bccent12 Walkmesh", "ff8_walkmesh"),
                   ("FF8_bccent12 Backgrounds", "ff8_bg_card")):
    col = bpy.data.collections.get(cname)
    assert col is not None, f"missing collection {cname}"
    assert any((o.type == tag) if tag == "CAMERA" else o.get(tag)
               for o in col.objects), f"{cname} has no {tag} content"
# The walkmesh defaults to Wire; the N-panel button flips to Textured and back.
assert walk.display_type == "WIRE", "walkmesh must default to Wire"
bpy.ops.ff8.toggle_walkmesh("EXEC_DEFAULT")
assert walk.display_type == "TEXTURED", "toggle did not switch to textured"
bpy.ops.ff8.toggle_walkmesh("EXEC_DEFAULT")
assert walk.display_type == "WIRE", "toggle did not switch back to wire"
print("collections + walkmesh display toggle OK")

# bccent12 has a single camera -> no timeline markers should exist
assert len(bpy.context.scene.timeline_markers) == 0, "single-camera field made markers"

# A multi-camera field (bgroom1a has 2) must get one marker per camera, each
# bound to its camera, so scrubbing the timeline flips through the shots.
result = bpy.ops.import_scene.ff8_field("EXEC_DEFAULT", field_name="bgroom1a")
assert result == {"FINISHED"}
scene = bpy.context.scene
markers = sorted(scene.timeline_markers, key=lambda m: m.frame)
assert len(markers) == 2, f"expected 2 camera markers, got {len(markers)}"
assert all(m.camera is not None for m in markers), "marker without a camera"
assert scene.frame_start == 1 and scene.frame_end == 2, "frame range not set"
print("markers:", [(m.name, m.frame, m.camera.name) for m in markers])

# bgroom1a stacks two background variants: each camera must get its own
# variant on its backdrop card (camera i -> variant i).
cams = sorted((o for o in scene.objects if o.type == "CAMERA"
               and o.name.startswith("FF8_bgroom1a")), key=lambda o: o.name)
assert len(cams) == 2, f"expected 2 bgroom1a cameras, got {len(cams)}"
bg_names = []
for c in cams:
    card = next(o for o in scene.objects if o.type == "MESH" and o.parent == c)
    tex = next(n for n in card.data.materials[0].node_tree.nodes
               if n.type == "TEX_IMAGE")
    bg_names.append(tex.image.name)
assert len(set(bg_names)) == 2, f"variants not assigned per camera: {bg_names}"
print("bg card images:", bg_names)

# Render resolution is scene-level; the import must match it to the background
# native size (320x224) so the camera frame keeps the PSX aspect, not 16:9.
assert (scene.render.resolution_x, scene.render.resolution_y) == (320, 224), \
    f"scene resolution not matched to background: " \
    f"{scene.render.resolution_x}x{scene.render.resolution_y}"
print("scene resolution:", scene.render.resolution_x, "x", scene.render.resolution_y)

# Camera Background Images: each camera carries its own variant as a Blender
# camera background image (the N-panel toggle's "off" mode), using the same
# image as that camera's card.
for c in cams:
    bgs = list(c.data.background_images)
    assert len(bgs) == 1, f"{c.name}: expected 1 background image, got {len(bgs)}"
    bg = bgs[0]
    assert bg.source == "IMAGE" and bg.image is not None, f"{c.name}: bad background image"
    assert bg.alpha == 1.0, f"{c.name}: background image alpha {bg.alpha} != 1.0"
    assert c.data.show_background_images, f"{c.name}: camera background images not enabled"
    card = next(o for o in scene.objects if o.type == "MESH" and o.parent == c)
    tex = next(n for n in card.data.materials[0].node_tree.nodes
               if n.type == "TEX_IMAGE")
    assert bg.image is tex.image, f"{c.name}: background image != card image"
print("camera background images:",
      [(c.name, list(c.data.background_images)[0].image.name) for c in cams])

# N-panel toggle: show_cards=False must hide every backdrop card in viewport
# and render; True must restore them. (3 cards: 1 bccent12 + 2 bgroom1a.)
cards = [o for o in scene.objects if o.get("ff8_bg_card")]
assert len(cards) == 3, f"expected 3 tagged cards, got {len(cards)}"
scene.ff8.show_cards = False
assert all(o.hide_viewport and o.hide_render for o in cards), "toggle off did not hide cards"
scene.ff8.show_cards = True
assert not any(o.hide_viewport or o.hide_render for o in cards), "toggle on did not show cards"
# The N-panel button flips the same property via an operator.
bpy.ops.ff8.toggle_bg("EXEC_DEFAULT")
assert not scene.ff8.show_cards, "button did not switch to camera images"
assert all(o.hide_viewport and o.hide_render for o in cards), "button did not hide cards"
bpy.ops.ff8.toggle_bg("EXEC_DEFAULT")
assert scene.ff8.show_cards, "button did not switch back to cards"
assert not any(o.hide_viewport or o.hide_render for o in cards), "button did not show cards"
print("N-panel toggle:", len(cards), "cards hidden/shown OK")

ff8.unregister()
print("OPERATOR TEST PASSED")