bl_info = {
    "name": "Final Fantasy VIII Field Importer",
    "author": "SonicBlue",
    "version": (1, 1, 0),
    "blender": (4, 0, 0),
    "location": "File > Import > Final Fantasy VIII Field",
    "description": "Import FF8 (PC) field cameras, walkmesh and backgrounds from the game archives",
    "doc_url": "",
    "category": "Import-Export",
}

import math
import os

import bpy
from bpy.props import StringProperty, EnumProperty, BoolProperty, PointerProperty
from mathutils import Matrix

from . import ff8lib
from .field_names import FIELD_IDS, FIELD_NAMES


class FF8Preferences(bpy.types.AddonPreferences):
    bl_idname = __name__

    data_dir: StringProperty(
        name="PC field folder",
        description="PC game Data folder containing field.fi/.fl/.fs (must be set by the user)",
        subtype="DIR_PATH",
        default="",
    )

    def draw(self, context):
        # Blender 5.x only draws what this method emits; properties are not
        # rendered automatically.
        self.layout.prop(self, "data_dir")


def _get_data_dir(context):
    # The Addon object exposes its settings through `.preferences`, not as
    # direct attributes; both may be missing if the addon entry is stale.
    addon = context.preferences.addons.get(__name__)
    prefs = getattr(addon, "preferences", None) if addon is not None else None
    return getattr(prefs, "data_dir", "") if prefs is not None else ""


# Field names come from field.fl (122 KB) only; caching avoids rescanning on
# every dropdown redraw. field.fs is 294 MB and must never be loaded here.
_FIELD_CACHE = {"dir": None, "items": None}


def _scan_fields(directory):
    """Return [(identifier, name, desc)] for every field in a game Data folder."""
    if _FIELD_CACHE["dir"] == directory and _FIELD_CACHE["items"] is not None:
        return _FIELD_CACHE["items"]
    items = []
    try:
        for base in ff8lib.FF8Archive.list_field_bases(directory):
            name = os.path.basename(base)
            # The archives only carry the internal name; show the in-game
            # place name next to it when the reference table knows one.
            place = FIELD_NAMES.get(name)
            items.append((name, f"{name} — {place}" if place else name, base))
    except Exception:
        pass
    if not items:
        items = [("none", "No fields found — set the game folder in add-on preferences", "")]
    _FIELD_CACHE["dir"] = directory
    _FIELD_CACHE["items"] = items
    return items


def _field_items(self, context):
    items = _scan_fields(_get_data_dir(context))
    q = self.search.lower()
    if q:
        # Filter after the cache; match internal name, place name and the
        # in-game map ID (bare "102" or Deling's zero-padded "0102").
        def hit(item):
            fid = FIELD_IDS.get(item[0])
            return (q in item[0] or q in item[1].lower()
                    or (fid is not None and (q == str(fid) or q == f"{fid:04d}")))
        items = [i for i in items if hit(i)]
    if not items:
        items = [("none", "No fields match — clear the search", "")]
    return items


class FF8_OT_import_field(bpy.types.Operator):
    """Import a Final Fantasy VIII field (cameras, walkmesh, background)"""
    bl_idname = "import_scene.ff8_field"
    bl_label = "Import FF8 Field"
    bl_options = {"REGISTER", "UNDO"}

    search: StringProperty(
        name="Search",
        description="Filter the field list by internal or place name",
        default="",
    )

    field_name: EnumProperty(
        name="Field",
        description="Field to import",
        items=_field_items,
    )

    def invoke(self, context, event):
        if not _get_data_dir(context):
            self.report({"ERROR"}, "Set the PC field folder in Preferences > Add-ons first")
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=480)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "search")
        layout.prop(self, "field_name")

    def execute(self, context):
        data_dir = _get_data_dir(context)
        if not os.path.isfile(os.path.join(data_dir, "field.fs")):
            self.report({"ERROR"}, "Set the PC field folder (with field.fs) in Preferences > Add-ons")
            return {"CANCELLED"}
        return import_field(context, data_dir, self.field_name, self)


# ---------------------------------------------------------------------------
# Import logic
# ---------------------------------------------------------------------------

def _mesh_from_walkmesh(name, tris, collection):
    """Build a Blender mesh object from parsed .id triangles (deduplicated verts)."""
    index = {}
    verts = []
    faces = []
    for tri in tris:
        face = []
        for (x, y, z) in tri:
            key = (x, y, z)
            vi = index.get(key)
            if vi is None:
                vi = len(verts)
                index[key] = vi
                verts.append((x * ff8lib.SCENE_SCALE / 4096.0,
                              y * ff8lib.SCENE_SCALE / 4096.0,
                              z * ff8lib.SCENE_SCALE / 4096.0))
            face.append(vi)
        if len(set(face)) == 3:
            faces.append(tuple(face))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.validate()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def _import_cameras(name, cams, collection, bg_height=None):
    objs = []
    for i, cam in enumerate(cams):
        data = bpy.data.cameras.new(f"{name}_cam{i}")
        zoom = cam["zoom"]
        if zoom > 0:
            # sensor_fit BEFORE angle: Blender derives the lens focal length
            # from the fit axis, so setting the angle under the default AUTO
            # fit and switching to VERTICAL afterwards renormalizes it onto
            # the 24 mm sensor height and shrinks the FOV by 24/36 (the
            # walkmesh then misses the background by 1.5x off-centre).
            data.sensor_fit = "VERTICAL"
            # The backdrop card fills the camera frame with the whole background
            # canvas, and the canvas is baked 1:1 in game screen pixels, centered
            # (deling's drawBackground). The vertical FOV must therefore span the
            # canvas half-height in game pixels at this zoom, not the 320x224
            # screen's 112 — else the walkmesh lines up with the background only
            # at the frame centre. For 320x224 canvases this is the game's own
            # FOV, 2*atan(112/zoom) (deling's computeFov).
            half = bg_height / 2.0 if bg_height else 112.0
            data.angle = 2.0 * math.atan(half / zoom)
        data.clip_start = 0.01
        data.clip_end = 1000.0
        obj = bpy.data.objects.new(f"{name}_cam{i}", data)
        obj.matrix_world = Matrix(ff8lib.camera_world_matrix(cam))
        collection.objects.link(obj)
        objs.append(obj)
    return objs


def _background_image(name, map_data, mim, state=0):
    """Composite .map+.mim into a packed image datablock (one background state).

    Returns (image, (width, height)); the native size doubles as the scene
    render resolution so the camera frame matches the background aspect.
    """
    try:
        width, height, pixels = ff8lib.composite_background(map_data, mim, state)
    except Exception as e:
        print("FF8 importer: background composite failed:", e)
        return None, None

    img = bpy.data.images.new(f"{name}_bg", width=width, height=height, alpha=True)
    # Composite rows are top-first (like deling's QImage); Blender wants
    # bottom-first, floats 0..1.
    flipped = bytearray()
    for y in range(height - 1, -1, -1):
        flipped += pixels[y * width * 4:(y + 1) * width * 4]
    img.pixels = [c / 255.0 for c in flipped]
    try:
        img.pack()
    except Exception:
        pass
    return img, (width, height)


def _add_background_cards(cam_objs, bg_imgs, bg_size, collection):
    """One backdrop card per camera: the game draws the field background as a
    screen-space overlay behind everything, so each camera gets a plane parented
    to it that exactly fills the camera frame with that state's composite.
    Fields stacking background variants (parameter 0 states) get one image per
    variant; camera i shows variant i, the last variant repeats.

    Real geometry with an emission material, so the background shows in the
    viewport and in renders (camera Background Images are viewport-only)."""
    bw, bh = bg_size
    # Well beyond any walkmesh/camera spread (~±80 m) and inside clip_end.
    dist = 300.0
    for i, cam in enumerate(cam_objs):
        img = bg_imgs[min(i, len(bg_imgs) - 1)]
        h = 2.0 * dist * math.tan(cam.data.angle_y * 0.5)
        w = h * bw / bh
        name = f"{cam.name}_bg"
        mesh = bpy.data.meshes.new(name)
        # Explicit UVs: image v=0 is the buffer's bottom row, so the composite's
        # top row (flipped into img.pixels by _background_image) lands on the
        # card's top edge — upright through the camera, like the game.
        mesh.from_pydata([(-w * 0.5, -h * 0.5, 0.0), (w * 0.5, -h * 0.5, 0.0),
                          (w * 0.5, h * 0.5, 0.0), (-w * 0.5, h * 0.5, 0.0)],
                         [], [(0, 1, 2, 3)])
        uv_layer = mesh.uv_layers.new(name="UVMap")
        for loop_i, uv in zip(mesh.polygons[0].loop_indices,
                              ((0, 0), (1, 0), (1, 1), (0, 1))):
            uv_layer.data[loop_i].uv = uv
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = img
        emit = mat.node_tree.nodes.new("ShaderNodeEmission")
        out = mat.node_tree.nodes.get("Material Output")
        if out is None:
            out = mat.node_tree.nodes.new("ShaderNodeOutputMaterial")
        mat.node_tree.links.new(tex.outputs["Color"], emit.inputs["Color"])
        mat.node_tree.links.new(emit.outputs["Emission"], out.inputs["Surface"])
        mesh.materials.append(mat)
        obj = bpy.data.objects.new(name, mesh)
        obj.parent = cam
        obj.location = (0.0, 0.0, -dist)
        obj["ff8_bg_card"] = True  # tags it for the N-panel visibility toggle
        collection.objects.link(obj)
    return cam_objs


def _set_camera_backgrounds(cam_objs, bg_imgs):
    """Attach each camera's composite as a Blender camera Background Image —
    the viewport-only alternative display the N-panel toggle switches to.
    Same per-state mapping as the cards: camera i shows variant i."""
    for i, cam in enumerate(cam_objs):
        img = bg_imgs[min(i, len(bg_imgs) - 1)]
        bg = cam.data.background_images.new()
        bg.source = "IMAGE"
        bg.image = img
        bg.alpha = 1.0               # default 0.5 washes the image out
        bg.frame_method = "STRETCH"  # fill the frame exactly like the card
        cam.data.show_background_images = True  # master viewport gate (default off)


def _add_camera_markers(scene, name, cam_objs):
    """Timeline markers, one per game camera, so scrubbing the timeline flips
    through the field's shots: Blender switches the scene camera at each
    marker whose camera is set. Only worth it for fields with 2+ cameras."""
    if len(cam_objs) < 2:
        return
    for i, obj in enumerate(cam_objs):
        marker = scene.timeline_markers.new(f"{name}_cam{i}", frame=i + 1)
        marker.camera = obj
    scene.frame_start = 1
    scene.frame_end = len(cam_objs)
    scene.frame_set(1)


def _get_collection(name, parent):
    """A child collection of parent, created on first use and reused after."""
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    if not any(c.name == name for c in parent.children):
        parent.children.link(col)
    return col


def import_field(context, directory, field_name, operator=None):
    data_dir = directory.rstrip("\\/")
    field_path = os.path.join(data_dir, "field")
    if not os.path.isfile(field_path + ".fs"):
        _report(operator, "ERROR", f"No field.fi/.fl/.fs found in {data_dir}")
        return {"CANCELLED"}

    try:
        archive = ff8lib.FF8Archive.from_path(field_path)
    except Exception as e:
        _report(operator, "ERROR", f"Cannot read archives: {e}")
        return {"CANCELLED"}

    inner = archive.open_field(field_name)
    if inner is None:
        _report(operator, "ERROR", f"Field '{field_name}' not found")
        return {"CANCELLED"}

    def component(ext):
        for p in inner.paths():
            if p.lower().endswith(ext):
                return inner.get(p)
        return None

    collection = context.collection or context.scene.collection
    short = os.path.basename(field_name)
    # One collection per content kind so the outliner can toggle them.
    cams_col = _get_collection(f"FF8_{short} Cameras", collection)
    walk_col = _get_collection(f"FF8_{short} Walkmesh", collection)
    bg_col = _get_collection(f"FF8_{short} Backgrounds", collection)

    # Camera list first: the background variant logic needs its count, and the
    # camera FOV needs the background canvas height (see _import_cameras).
    ca = component(".ca")
    cams = ff8lib.parse_cameras(ca) if ca else []

    # Background: one composited image per background state the cameras need
    # (scene variants get one per camera; cosmetic effect frames get a single
    # base image), each shown on a backdrop card parented to its camera
    map_data = component(".map")
    mim = component(".mim")
    bg_imgs = []
    bg_size = None
    if map_data and mim:
        for state in ff8lib.background_states(map_data, len(cams)):
            img, size = _background_image(f"FF8_{short}_s{state}", map_data, mim, state)
            if img is not None:
                bg_imgs.append(img)
                bg_size = bg_size or size
    if bg_size:
        # Render resolution is scene-level in Blender (Output Properties), not
        # per camera; match the scene to the background's native size so the
        # camera frame keeps the background's aspect instead of stretching it.
        context.scene.render.resolution_x, context.scene.render.resolution_y = bg_size

    # Cameras
    cam_objs = _import_cameras(f"FF8_{short}", cams, cams_col,
                               bg_height=bg_size[1] if bg_size else None)
    if cam_objs:
        context.scene.camera = cam_objs[0]
        _add_camera_markers(context.scene, f"FF8_{short}", cam_objs)

    # Walkmesh (the field's mesh)
    idata = component(".id")
    walk_obj = None
    if idata:
        tris = ff8lib.parse_walkmesh(idata)
        if tris:
            walk_obj = _mesh_from_walkmesh(f"FF8_{short}_walkmesh", tris, walk_col)
            walk_obj["ff8_walkmesh"] = True
            # Wire by default: the walkmesh is a reference, not the look.
            walk_obj.display_type = ("TEXTURED"
                                     if context.scene.ff8.walkmesh_textured else "WIRE")

    if bg_imgs and cam_objs:
        _add_background_cards(cam_objs, bg_imgs, bg_size, bg_col)
        _set_camera_backgrounds(cam_objs, bg_imgs)

    _report(operator, "INFO", f"Imported field '{short}': "
            f"{len(cam_objs)} camera(s), walkmesh {'yes' if walk_obj else 'no'}, "
            f"background {'yes (' + str(len(bg_imgs)) + ' card(s))' if bg_imgs else 'no'}")
    return {"FINISHED"}


def _report(operator, level, msg):
    if operator is not None:
        operator.report({level}, msg)
    else:
        print(f"FF8 importer [{level}]: {msg}")


# ---------------------------------------------------------------------------
# N-panel: toggle between backdrop cards and camera Background Images
# ---------------------------------------------------------------------------

def _update_card_visibility(self, context):
    scene = context.scene
    if scene is None:
        return
    for obj in scene.objects:
        if obj.get("ff8_bg_card"):
            obj.hide_viewport = not self.show_cards
            obj.hide_render = not self.show_cards


def _update_walkmesh_display(self, context):
    for obj in context.scene.objects:
        if obj.get("ff8_walkmesh"):
            obj.display_type = "TEXTURED" if self.walkmesh_textured else "WIRE"


class FF8SceneSettings(bpy.types.PropertyGroup):
    show_cards: BoolProperty(
        name="Background cards",
        description="Show the background on backdrop cards; off shows the "
                    "camera Background Images (viewport only)",
        default=True,
        update=_update_card_visibility,
    )
    walkmesh_textured: BoolProperty(
        name="Walkmesh textured",
        description="Show the walkmesh textured instead of wire in the "
                    "viewport; the N-panel button toggles it",
        default=False,
        update=_update_walkmesh_display,
    )


class FF8_OT_toggle_bg(bpy.types.Operator):
    """Switch the field background between backdrop cards and camera Background Images"""
    bl_idname = "ff8.toggle_bg"
    bl_label = "Switch Background Mode"

    def execute(self, context):
        context.scene.ff8.show_cards = not context.scene.ff8.show_cards
        return {"FINISHED"}


class FF8_OT_toggle_walkmesh(bpy.types.Operator):
    """Switch the walkmesh viewport display between Wire and Textured"""
    bl_idname = "ff8.toggle_walkmesh"
    bl_label = "Switch Walkmesh Display"

    def execute(self, context):
        ff8_settings = context.scene.ff8
        ff8_settings.walkmesh_textured = not ff8_settings.walkmesh_textured
        return {"FINISHED"}


class VIEW3D_PT_ff8_field(bpy.types.Panel):
    bl_label = "FF8 Field"
    bl_idname = "VIEW3D_PT_ff8_field"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "FF8"

    @classmethod
    def poll(cls, context):
        return any(o.get("ff8_bg_card") or o.get("ff8_walkmesh")
                   for o in context.scene.objects)

    def draw(self, context):
        show = context.scene.ff8.show_cards
        self.layout.operator("ff8.toggle_bg",
                             text="Switch to camera images" if show else "Switch to cards")
        textured = context.scene.ff8.walkmesh_textured
        self.layout.operator("ff8.toggle_walkmesh",
                             text="Switch walkmesh to textured" if not textured
                             else "Switch walkmesh to wire")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def menu_func(self, context):
    self.layout.operator(FF8_OT_import_field.bl_idname, text="Final Fantasy VIII Field (PC)")


classes = (FF8Preferences, FF8_OT_import_field, FF8SceneSettings,
           FF8_OT_toggle_bg, FF8_OT_toggle_walkmesh, VIEW3D_PT_ff8_field)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu_func)
    bpy.types.Scene.ff8 = PointerProperty(type=FF8SceneSettings)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_func)
    del bpy.types.Scene.ff8
    for cls in classes:
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()