"""Audit: which fields would composite to a (nearly) black background?

Structural check over every field's .map — no .mim pixel work, runs in seconds:

* FIXED  — the biggest tile group lived in a non-zero parameter at state 0
  (the bccent_1 bug: scene in parameter 1, only the door drawn before the
  fix). These are black under the old rule, correct under the current one.
* BLACK  — the biggest tile group lives in a non-zero parameter at a NON-zero
  state, i.e. hidden behind a script-controlled state the importer never
  enables; these still composite to mostly black.

    python audit_backgrounds.py [DataDir]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "ff8_field_importer"))
import ff8lib
import testdata

DATA = testdata.data_dir(sys.argv[1] if len(sys.argv) > 1 else None)

archive = ff8lib.FF8Archive.from_path(os.path.join(DATA, "field"))
fixed, black, ok = [], [], 0
for base in ff8lib.FF8Archive.list_field_bases(DATA):
    name = os.path.basename(base)
    inner = archive.open_field(base)
    path = next((p for p in inner.paths() if p.lower().endswith(".map")), None)
    if path is None:
        black.append((name, "no .map"))
        continue
    map_data = inner.get(path)
    term = map_data.rfind(b"\xff\x7f")
    tiles = ff8lib._parse_tiles(map_data, "new", len(map_data) - term)
    counts = {}
    for t in tiles:
        key = (t["parameter"], t["state"])
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        black.append((name, "empty .map"))
        continue
    (param, state), n = max(counts.items(), key=lambda kv: kv[1])
    if param == 0:
        ok += 1                      # scene variants: state is per-camera, intended
    elif param == 255 or state == 0:
        ok += 1                      # drawn by the current rule
    elif any(p != 0 and s == 0 for (p, s) in counts) and \
            max(counts.values()) == n:
        fixed.append((name, param, state, n, len(tiles)))
    else:
        black.append((name, f"biggest group ({param},{state})={n}/{len(tiles)} hidden"))

print(f"FIXED by the parameter-0 default: {len(fixed)}")
for name, param, state, n, total in fixed:
    print(f"  {name}: scene in parameter {param} ({n}/{total} tiles)")
print(f"STILL BLACK (scene hidden in a non-zero state): {len(black)}")
for name, why in black:
    print(f"  {name}: {why}")
print(f"OK: {ok}")
