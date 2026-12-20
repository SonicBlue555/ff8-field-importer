# FF8 Field Importer for Blender

Import Final Fantasy VIII (PC/Eidos) field data into Blender:

- **Cameras** (`.ca`) — one camera object per game camera, with the game's
  exact position and orientation, and a vertical FOV that spans the background
  canvas (`2*atan((canvas_height/2)/zoom)`; on 320x224 canvases that is the
  game's own `2*atan(112/zoom)`).
- **Walkmesh** (`.id`) — the field ground geometry as a mesh (`(x,y,z)/4096`).
- **Backgrounds** (`.map` + `.mim`) — composited to packed images (deling's
  full tile-extent canvas, the native size of the reference rips) and shown on
  a **backdrop card** per camera: a plane parented to the camera that exactly
  fills the camera frame, like the game's screen-space overlay. Being real
  geometry with an emission material, it shows in the viewport and in renders.
  Parameter 0 of a `.map` stacks per-state content, and the importer tells the
  two field kinds apart (surveyed over all 897 fields):
  - **Scene variants** (no ungated parameter-255 tiles): each state redraws the
    whole scene — e.g. `bgroom_1`'s classroom/reception, `epwork3`'s two room
    views. One image per state, camera *i* shows state *i*.
  - **Cosmetic effect frames** (parameter-255 base scene plus states of near
    equal tile count): rain, glows, flickering lights the game cycles via
    field script — e.g. `ehnoki1`'s rain over one wall. One image: the base
    plus the first state, shared by all cameras.
  Prop / light / animation parameter groups draw their state 0 on top, like
  deling's default active set; only their non-zero states (animation frames)
  are skipped so frames never overlap. This is also what makes the few fields
  whose whole scene lives in a non-zero parameter (e.g. `bccent_1`) visible.
  Each field's composite keeps its own native canvas size (e.g. bgroom1a
  320x224, bchtl1a 384x304); on import the scene's output resolution is set
  to that size, because render resolution in Blender is a scene property
  (Output Properties), not per camera.
- **Timeline markers** — fields with 2+ cameras get one marker per camera, so
  scrubbing the timeline flips through the field's shots (storyboard style).

Formats were reverse-engineered from [deling](https://github.com/myst6re/deling)
(GPL-3.0); this is an independent Python re-implementation. The in-game place
names shown in the field dropdown come from the community reference table in
[ff8-speedruns/ff8-memory](https://github.com/ff8-speedruns/ff8-memory)
(GPL-3.0) — the game archives themselves only store the internal name.
The add-on is released under **GPL-3.0** (see [License](#license)).

No game data is included: you need your own copy of Final Fantasy VIII (PC) to
use the importer.

## Install

Copy the `ff8_field_importer` folder into your Blender addons directory
(e.g. `%APPDATA%\Blender Foundation\Blender\<version>\scripts\addons\`),
then enable **Import-Export: Final Fantasy VIII Field Importer** in
Edit > Preferences > Add-ons.

Or download the zip from the [Releases](../../releases) page (or zip the folder
yourself) and use Preferences > Add-ons > Install... from the zip.

## Use

1. **Edit > Preferences > Add-ons > Final Fantasy VIII Field Importer**:
   set **PC field folder** to the game's `Data` directory (the one
   containing `field.fi`, `field.fl`, `field.fs`). The add-on ships with no
   default folder; this is set once and applies to every import.
2. `File > Import > Final Fantasy VIII Field (PC)`: a small dialog
   opens with **Search** and a **Field** dropdown (same as the FF7/FF9
   importers — no file browser, the Data folder comes from the preferences).
   Pick the field and press OK. The dropdown shows each field's internal name
   together with its in-game place name where known (e.g. `bccent_1 — Balamb
   - Town Square`); fields the reference table doesn't cover show the bare
   name. Type in **Search** to filter the ~900 fields by internal name, place
   name or in-game map ID (e.g. `balamb`, or Deling's `0102` for `bccent_1`);
   the dropdown is click-to-select and scrolls when long.
   If no folder is set, the import asks you to set it first.

The game's coordinate units are arbitrary; `ff8lib.SCENE_SCALE` (currently
10) converts them to Blender meters — typical fields land at ~10 m, the
largest at ~160 m. Adjust that one constant if you want a different feel.
Note: backdrop cards are real geometry, so they appear in F12 renders; in the
viewport they need Material Preview or Rendered shading (Solid shading hides
the texture). Each card is named `<camera>_bg` and parented to its camera.
These are pre-rendered images meant to be shown as-is, so for colors that match
the game set the scene's **View Transform** (Output Properties > Color
Management) to **Standard** — Blender's default **AgX** filmic-look applies and
washes the backgrounds out. The add-on leaves your color management untouched.

The camera's vertical FOV spans the whole background canvas (not just the
320x224 game screen), because the backdrop card fills the frame with the
full canvas. That keeps the walkmesh aligned with the background through the
camera at every field size — verified to sub-pixel accuracy against deling's
own projection in `test_alignment.py`.

**Browsing the field's cameras:** fields with 2+ cameras get a timeline marker
per camera. Drag the timeline playhead (or press arrow keys on the timeline) to
cut between the field's actual game shots, each with its own zoom.

**Switching between cards and camera Background Images:** each imported camera
also carries its background as a Blender *camera Background Image* (viewport
only). The **N-panel → FF8** tab has a button that flips between the two modes
("Switch to camera images" / "Switch to cards"): with cards on, the background
shows on the textured card (renders in F12); with cards off, the cards are
hidden and the camera Background Images show instead — lighter, but visible
only through the camera and never in F12 renders. Keep cards on to render the
background.

**Collections and walkmesh display:** each import puts its cameras, walkmesh
and backdrop cards in their own collections (`FF8_<field> Cameras`,
`FF8_<field> Walkmesh`, `FF8_<field> Backgrounds`) so the outliner can toggle
them on or off. The walkmesh shows as **Wire** by default (it is a reference,
not the look); the N-panel button switches it between Wire and Textured.

## Tests

All tests need the FF8 PC `Data` folder (the one containing `field.fi`, `field.fl`,
`field.fs`). Pass it as an argument or set the `FF8_DATA` environment variable —
there is no built-in default. For the Blender tests pass the folder after `--`,
e.g. `blender.exe --background --python test_operator.py -- "<path-to-Data>"`.

```
python test_ff8lib.py [DataDir]  # pure-Python parser checks (no Blender)
blender.exe --background --python test_import.py -- [DataDir] [field]  # import + renders
blender.exe --background --python test_operator.py -- [DataDir]        # operator registration
blender.exe --background --python test_alignment.py -- [DataDir]       # walkmesh/background alignment vs deling
python dump_bg.py [DataDir] [field] [out.png]  # dump a background to PNG for inspection
python audit_backgrounds.py [DataDir]          # scan every field for black-background risk
```

## License

GPL-3.0 — see [LICENSE](LICENSE).

The field format was reverse-engineered from
[deling](https://github.com/myst6re/deling) (GPL-3.0, myst6re), and the
in-game place names in `ff8_field_importer/field_names.py` come from
[ff8-speedruns/ff8-memory](https://github.com/ff8-speedruns/ff8-memory)
(GPL-3.0).

Final Fantasy VIII is a trademark of Square Enix. This project is not
affiliated with or endorsed by Square Enix and ships no game data.