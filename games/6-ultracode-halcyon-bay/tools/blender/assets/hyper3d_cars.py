"""hyper3d_cars.py - Hyper3D Rodin car models for Halcyon Bay (EXPERIMENT, branch hyper3d-models).

NOT part of the Fable 5.2 benchmark build: the benchmark prompt (section 2) forbids external 3D
generation. This module swaps chosen car models for Hyper3D Rodin Gen-2.5 generations that were split
into parts with Rodin BANG, and fits them to the vehicle contract (docs/ARCHITECTURE.md 8.2).
Sister module of hyper3d_weapons.py (same workflow, same lessons).

Run inside ONE execute_blender_code call (atomic, never relies on selection):

    import sys, importlib
    P = r"G:\\YouTube\\Fable 5.2 Effort Test GTA\\Ultracode\\tools\\blender"
    for p in (P, P + r"\\assets"):
        if p not in sys.path: sys.path.append(p)
    import gta_bl as G; importlib.reload(G)
    import car_kit as K; importlib.reload(K)
    import hyper3d_cars as HC; importlib.reload(HC)
    G.assert_master()
    HC.build("sports"); HC.export("sports"); HC.drop_raw("sports"); G.save()
    # back to the procedural model:
    # HC.restore_original("sports"); then re-export it with its own module (cars_a / cars_b /
    # cars_service: <module>.export("<id>")) or copy qa/original_models/vehicles/<id>.glb back; G.save()

What build(<id>) does:
1. imports the BANG GLB (spec(id)["src"], downloaded from Hyper3D: one mesh per part, all parts share
   one baked texture set) into the collection HYPER3D_RAW as '<id>_bang_p<N>' (parked far above),
2. keeps the procedural model for comparison: root '<id>' -> '<id>_lowpoly_orig' (children
   '<id>_lowpoly_orig:<Part>') in HYPER3D_ORIGINALS, lifted ORIG_LIFT above its slot (the GLB copy is in
   qa/original_models/vehicles/),
3. creates the new root '<id>' on the same slot (gta_author = 'hyper3d'). The BANG parts are rotated
   nose +Y, scaled to the length of the procedural model, origin on the ground under the centre, then
   classified by shape: 4 (6) wheels -> Wheel_FL/FR(/ML/MR)/RL/RR (origin = wheel centre, axle = X),
   the thin side panels -> Door_FL/FR(/RL/RR) (origin on the front hinge line, at the door bottom), the
   largest part + every other part (e.g. a split-off windshield) -> Body. Each part is welded,
   decimated to the game budget and gets the smooth Rodin normals back (custom normals transfer from
   the untouched BANG mesh). One material M_<Id>_Rodin (the BANG texture set), no M_Paint_* / M_Glass.
4. Body_LOD1 = Body + doors decimated to LOD_RATIO of the Body.
5. Markers (Seat_*, Exit_*, Light_*, Exhaust*, Engine, Siren ...) and the Col_* helpers are copied from
   the procedural model and stretched from its Body bounds onto the new Body bounds (Exit_* stay on the
   ground). Parts / materials of the procedural model that the Rodin car does not get: lost(id).
   BANG splits are not always clean: wheels may carry half-shafts / an axle (cut off by _trim_wheel),
   a wheel may stay glued in the body (spec 'glued_wheels'), doors may come back glued pairwise through
   the cabin or as closed volumes (left in the Body); spec 'parts' names a BANG part by hand.
"""
import bpy
import bmesh
import math
import os
import re
from mathutils import Vector, Matrix

import gta_bl as G
import car_kit as K

AUTHOR = "hyper3d"
RAW_COLL = "HYPER3D_RAW"
ORIG_COLL = "HYPER3D_ORIGINALS"
RAW_PARK = Vector((0.0, 0.0, 300.0))          # raw imports are parked far above the island
ORIG_LIFT = Vector((0.0, 0.0, 3.0))           # the kept procedural car floats above its slot
SEP = K.NAME_SEP                              # Blender names '<asset>:<Part>', stripped on export

TEX_MAX = 2048           # BANG 'High' bakes 4096^2 textures; cars get 2K like the Rodin weapons (VRAM / exe size)
BUDGET_BODY = 25000      # Body (all non-wheel, non-door BANG parts together)
BUDGET_WHEEL = 2000      # per wheel
BUDGET_DOOR = 2500       # per door
LOD_RATIO = 0.20         # Body_LOD1 tris / Body tris (contract: <= 25 %)

RODIN = ("rodin_generate Gen-2.5-High, texture_delight, refs Cars/%s main + opposite; "
         "rodin_generate_bang resolution High, strength 7, instruction %r")
BANG_2DOOR = "body, front left wheel, front right wheel, rear left wheel, rear right wheel, front left door, front right door"
BANG_4DOOR = BANG_2DOOR + ", rear left door, rear right door"

# 'rot'   = rotations [(axis, degrees), ...] applied in order to the raw BANG parts (nose -> +Y, up +Z)
# 'doors' = 2 or 4 (sanity check of the BANG split)
# 'parts' = optional manual roles {'p4': 'Body', 'p2': 'Door_FR', ...} overriding the classifier
# 'length'= optional; default = length of the procedural model (visible parts)
SPECS = {
    "sports": {
        "generation_id": "f1a0dfcb-0165-4d8a-a1d6-c0eddb7b883b",
        "bang_id": "262ce818-36fd-493d-be2d-3269fee2b1bf",
        "rot": [("Z", 180.0)],            # raw BANG: nose -Y, up +Z
        "doors": 2,
        "bang": BANG_2DOOR,               # BANG returned 8 parts: + the windshield (merged into Body)
    },
}

# The 2026-11-17 batch (all seven rodin_generate started 16:46, BANG started as each finished, 16:50-16:52).
SPECS.update({
    "pickup": {"generation_id": "d35610fe-912d-42c9-86c2-3fdba2040fe2",
               "bang_id": "9ca2a04e-4910-474e-a0a0-ee6561294e70", "rot": [("Z", 180.0)], "doors": 4,
               # BANG: p4 = front left wheel WITH the whole front axle + differential (1.5 m wide: trimmed by
               # _trim_wheel, the axle goes into the Body), half-shafts on the others; only 2 doors (the
               # crew-cab reference has 4).
               "parts": {"p4": "Wheel_FL", "p2": "Wheel_FR", "p3": "Wheel_RL", "p0": "Wheel_RR"}},
    "muscle": {"generation_id": "79d28960-17ae-4444-9e88-dfc3edf6f5eb",
               "bang_id": "d55e38d9-5b1f-4d41-b8f6-6aaecd9f4d1f", "rot": [("Z", 180.0)], "doors": 2},
    "suv": {"generation_id": "eb1da30d-901a-4622-9a43-13a8e30511ec",
            "bang_id": "cb19c216-b8e6-41d6-8cc2-f0563b64814a", "rot": [("Z", 180.0)], "doors": 4},
    "ambulance": {"generation_id": "c71f9c11-09c9-4a09-9353-8618c3174e27",
                  "bang_id": "50882be5-32f0-420a-ae20-76b46cbb2df3", "rot": [("Z", 180.0)], "doors": 4,
                  "barn_rear": True,      # Door_RL / Door_RR = the two rear wings of the box (as the old model)
                  # BANG: p7 = LEFT (driver) cab door with its mirror (0.57 m thick -> not caught by the
                  # classifier); p0 / p6 = the rear corner posts with the tail lamps (asked for as 'rear
                  # doors'); p4 = tow hook; the right cab door and the rear wings stayed in the body.
                  "parts": {"p7": "Door_FL"}},
    "firetruck": {"generation_id": "225fc693-eb95-4dc5-a33e-1c889f3dd90e",
                  "bang_id": "2b389767-38a7-48bf-a746-55737af7ff0e", "rot": [("Z", 180.0)], "doors": 4,
                  # BANG: the 4 cab 'doors' came back as puffy closed volumes (~0.8 m thick) -> left in the Body;
                  # p3 = a lumpy hub cap split off the front right wheel -> joined to that wheel; p5 = roof sign
                  "parts": {"p3": "Wheel_FR+"}},
    "police_cruiser": {"generation_id": "5622b244-1c03-4603-9982-9db783c39ca3",
                       "bang_id": "08e29c11-ef0b-447e-9832-cba0c4205187", "rot": [("Z", 180.0)], "doors": 4},
    "taxi": {"generation_id": "9a9da8c7-28e0-49e0-b9e9-b30931b0b83a",
             "bang_id": "8f5bb7c6-130a-4694-92f1-80e8af4a8273", "rot": [("Z", 180.0)], "doors": 4,
             # BANG returned 5 parts: 3 wheels, the body WITH the front left wheel, and all four doors as one
             # full-width piece through the cabin (left in the Body). The glued wheel is cut out of the body.
             "glued_wheels": {"Wheel_FL": "Wheel_FR"},
             "wheel_source": "R"},            # mirror the clean BANG wheels onto the left (FL was cut out)
})

# Old cars without a Rodin reference get the nearest Rodin car instead (user decision 2026-11-17 evening:
# no procedural cars left among the cars / services). The donor's BANG parts are fitted into the old
# car's size (spec 'fit' inside) and get the old car's markers / collision helpers. 'cut' = 'lightbar':
# the donor's roof light bar is cut away (civilian look), see LIGHTBARS / _cut_box.
VARIANTS = {
    # civilian look (user, 2026-11-17): the police body without its light bar still read as a police car
    "sedan": {"donor": "muscle"},
    "compact": {"donor": "sports"},
    "van": {"donor": "ambulance", "cut": "lightbar"},
    "box_truck": {"donor": "firetruck", "cut": "lightbar"},
    "swat_van": {"donor": "police_cruiser"},            # stays a police car: keeps the light bar
}
# light bar boxes, relative to the donor Body bounds: (|x| < fx * half width, fy0 .. fy1 of the length
# measured from the rear, z above fz0 of the height). Measured on the fitted bodies 2026-11-17.
LIGHTBARS = {
    "police_cruiser": (0.72, 0.41, 0.53, 0.90),        # roof 1.47 m, bar 1.47-1.63 m, y -0.35..0.05
    "ambulance": (0.70, 0.49, 0.61, 0.925),            # roof 2.63 m, bar to 2.86 m, y 0.0..0.45
    "firetruck": (0.70, 0.78, 0.88, 0.80),             # bar on the cab roof (roof 2.40, bar to 2.61 m at the
                                                       # box_truck scale), the ladder ends behind it
}

_IMG_ROLES = {"texture_diffuse": "BaseColor", "texture_normal": "Normal",
              "texture_metallic-texture_roughness": "MetalRough"}

LOST_REASONS = (
    ("Mod_", "tuning part not made: the Rodin car has one baked texture (no M_Paint_*), tuning parts are not visible"),
    ("Glass_", "separate breakable window pane not made: the windows are painted into the Rodin texture"),
    ("Hood", "hinged lid is part of the Rodin Body: does not open"),
    ("Trunk", "hinged lid is part of the Rodin Body: does not open"),
    ("Tailgate", "hinged lid is part of the Rodin Body: does not open"),
    ("Roof_Convertible", "folding roof is part of the Rodin Body: the roof does not fold"),
    ("SteeringWheel", "not split by BANG (inside the Rodin Body): no turning steering wheel"),
    ("TaxiSign", "roof sign is part of the Rodin Body: the 'for hire' sign does not light up"),
    ("Wheel_", "the Rodin model has fewer axles (as its reference): no wheel here"),
)
LOST_MATERIALS = (
    ("M_Paint", "repaint / livery colour gone: one baked Rodin texture"),
    ("M_Siren", "light bar does not flash (emissive siren surface gone; the Siren marker light stays)"),
    ("M_Headlight", "lamp surface does not glow (emissive material gone; the marker lights stay)"),
    ("M_Taillight", "lamp surface does not glow (emissive material gone; the marker lights stay)"),
    ("M_Indicator", "indicators do not blink (emissive material gone)"),
    ("M_ReverseLight", "reverse lamp does not glow (emissive material gone)"),
    ("M_Glass", "no see-through glass: windows painted into the Rodin texture"),
)


def spec(name):
    """SPECS entry with the defaults filled in (VARIANTS: the donor's entry + the variant's keys)."""
    if name in VARIANTS:
        v = VARIANTS[name]
        d = spec(v["donor"])
        s = {k: d[k] for k in ("generation_id", "bang_id", "rot", "doors", "parts", "glued_wheels",
                               "wheel_source", "barn_rear", "normals", "smooth_angle", "src", "bang") if k in d}
        s.update(v)
        s["rodin"] = "%s (variant of the Rodin %s)" % (d["rodin"], v["donor"])
        s["material"] = "M_%s_Rodin" % _camel(name)
        return s
    s = dict(SPECS[name])
    s.setdefault("src", os.path.join("qa", "hyper3d_raw", name, name + "_bang_pbr.glb"))
    s.setdefault("material", "M_%s_Rodin" % _camel(name))
    s.setdefault("rot", [])
    s.setdefault("doors", 2)
    s.setdefault("parts", {})
    s.setdefault("normals", NORMAL_MAPPING)
    s.setdefault("smooth_angle", SMOOTH_ANGLE)
    s.setdefault("bang", BANG_4DOOR if s["doors"] == 4 else BANG_2DOOR)
    s.setdefault("rodin", RODIN % (name, s["bang"]))
    return s


def _camel(name):
    return "".join(p.capitalize() for p in name.split("_"))


def base_name(n):
    return re.sub(r"\.\d{3}$", "", n)


def short(ob):
    return ob.name.split(SEP, 1)[1] if SEP in ob.name else ob.name


def _coll(name):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    return c


def _project_path(rel):
    return os.path.join(G.PROJECT_DIR, rel)


def _coords(me):
    import numpy as np
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def _xform(co, m):
    import numpy as np
    a = np.array(m)
    return co @ a[:3, :3].T + a[:3, 3]


def _tris(me):
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def _bbox_np(co):
    return Vector(co.min(0).tolist()), Vector(co.max(0).tolist())


def _clear_custom_normals(ob):
    me = ob.data
    if not me.has_custom_normals:
        return "none"
    if "custom_normal" in me.attributes:
        me.attributes.remove(me.attributes["custom_normal"])
        if not me.has_custom_normals:
            return "attribute removed"
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob],
                                   selected_editable_objects=[ob]):
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    return "cleared" if not me.has_custom_normals else "STILL PRESENT"


# ------------------------------------------------------------------------------------------------
# raw BANG import
# ------------------------------------------------------------------------------------------------
def raw_parts(name):
    return sorted((o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith(name + "_bang_p")),
                  key=lambda o: int(re.sub(r"\D", "", o.name.rsplit("_p", 1)[1]) or 0))


def import_raw(name):
    """The BANG parts as downloaded ('<id>_bang_p<N>' under '<id>_bang_ROOT'), parked in HYPER3D_RAW."""
    parts = raw_parts(name)
    if parts:
        return parts
    sp = spec(name)
    src = _project_path(sp["src"])
    if not os.path.exists(src):
        raise RuntimeError("raw BANG GLB missing: " + src)
    G.object_mode()
    before = set(bpy.data.objects)
    res = bpy.ops.import_scene.gltf(filepath=src)
    if 'FINISHED' not in res:
        raise RuntimeError("glTF import returned %r" % (res,))
    new = [o for o in bpy.data.objects if o not in before]
    coll = _coll(RAW_COLL)
    for o in new:
        G.link(o, coll)
        o.select_set(False)
    for o in new:
        if o.type == 'MESH':
            m = re.search(r"(\d+)$", o.name)
            o.name = "%s_bang_p%s" % (name, m.group(1) if m else len(new))
        else:
            o.name = name + "_bang_ROOT"
            o.location = RAW_PARK
    parts = raw_parts(name)
    print("RAW imported %s: %d parts, tris %s" % (name, len(parts), [_tris(p.data) for p in parts]))
    return parts


def drop_raw(name):
    """Delete the parked BANG import (its textures stay: the fitted material uses them)."""
    objs = [o for o in bpy.data.objects if o.name.startswith(name + "_bang_")]
    mats = set()
    meshes = set()
    for o in objs:
        if o.type == 'MESH':
            meshes.add(o.data)
            mats.update(m for m in o.data.materials if m is not None)
        bpy.data.objects.remove(o, do_unlink=True)
    for me in meshes:
        if me.users == 0:
            bpy.data.meshes.remove(me)
    for m in mats:
        if m.users == 0:
            bpy.data.materials.remove(m)
    return len(objs)


def _raw_mat(o):
    """Matrix of a BANG part relative to its (parked) import root."""
    root = o.parent
    return (root.matrix_world.inverted() @ o.matrix_world) if root is not None else o.matrix_world.copy()


# ------------------------------------------------------------------------------------------------
# keeping / restoring the procedural model
# ------------------------------------------------------------------------------------------------
def _rename_prefix(objs, old, new):
    for o in objs:
        if o.name.startswith(old + SEP):
            o.name = new + SEP + o.name[len(old) + len(SEP):]
        d = o.data
        if d is not None and d.name.startswith(old + SEP):
            d.name = new + SEP + d.name[len(old) + len(SEP):]


def keep_original(name):
    """Rename the procedural root '<id>' (and '<id>:<Part>' children) to '<id>_lowpoly_orig' and park it
    in HYPER3D_ORIGINALS, ORIG_LIFT above its slot."""
    orig_name = name + "_lowpoly_orig"
    orig = bpy.data.objects.get(orig_name)
    if orig is not None:
        return orig
    old = bpy.data.objects.get(name)
    if old is None:
        raise RuntimeError("no procedural model %r to keep" % name)
    if old.get("gta_author") == AUTHOR:
        raise RuntimeError("%r is already a hyper3d model and no original is kept" % name)
    old["hyper3d_home_coll"] = old.users_collection[0].name
    old["hyper3d_home_slot"] = list(old.location)
    kids = list(old.children_recursive)
    _rename_prefix(kids, name, orig_name)
    old.name = orig_name
    coll = _coll(ORIG_COLL)
    for o in [old] + kids:
        G.link(o, coll)
    old.location = Vector(old["hyper3d_home_slot"]) + ORIG_LIFT
    return old


def restore_original(name):
    """Undo: delete the Rodin root and put the procedural model back under its own name and slot."""
    G.object_mode()
    cur = bpy.data.objects.get(name)
    if cur is not None:
        if cur.get("gta_author") != AUTHOR:
            raise RuntimeError("%r is not a hyper3d model - not touching it" % name)
        G.delete_hierarchy(name)
    orig = bpy.data.objects.get(name + "_lowpoly_orig")
    if orig is None:
        raise RuntimeError("no kept original for %r" % name)
    kids = list(orig.children_recursive)
    _rename_prefix(kids, orig.name, name)
    orig.name = name
    coll = bpy.data.collections[orig["hyper3d_home_coll"]]
    for o in [orig] + kids:
        G.link(o, coll)
    orig.location = Vector(orig["hyper3d_home_slot"])
    print("RESTORED procedural", name)
    return orig


def _orig_child(orig, part):
    return bpy.data.objects.get(orig.name + SEP + part)


def _orig_bbox(orig, parts=None):
    """Bounds (in the orig root space) of the visible meshes of the procedural car, or of `parts`."""
    import numpy as np
    inv = orig.matrix_world.inverted()
    pts = []
    for o in orig.children_recursive:
        if o.type != 'MESH':
            continue
        sn = short(o)
        if parts is not None:
            if sn not in parts:
                continue
        elif sn.startswith(("Col_", "Mod_")) or sn == "Body_LOD1":
            continue
        pts.append(_xform(_coords(o.data), inv @ o.matrix_world))
    return _bbox_np(np.concatenate(pts))


# ------------------------------------------------------------------------------------------------
# fitting
# ------------------------------------------------------------------------------------------------
def _orient(sp):
    m = Matrix.Identity(4)
    for ax, deg in sp["rot"]:
        m = Matrix.Rotation(math.radians(deg), 4, ax) @ m
    return m


def fit_matrix(name, parts=None, length=None):
    """raw BANG space -> car space (nose +Y, origin on the ground under the centre). Size: spec 'fit' =
    'inside' (default since 2026-11-17 evening, user decision: the Rodin cars were too big) - one uniform
    scale so that neither length, width nor height exceeds the procedural car's (visible parts); 'length'
    - the procedural car's length (the first build: Rodin proportions made the cars 10-37 % wider / taller)."""
    import numpy as np
    sp = spec(name)
    parts = parts or import_raw(name)
    rot = _orient(sp)
    co = np.concatenate([_xform(_coords(p.data), rot @ _raw_mat(p)) for p in parts])
    mn, mx = _bbox_np(co)
    orig = bpy.data.objects.get(name + "_lowpoly_orig") or bpy.data.objects.get(name)
    omn, omx = _orig_bbox(orig)
    osz, nsz = omx - omn, mx - mn
    if length is None:
        length = sp.get("length")
    if length is not None:
        s = length / nsz.y
    elif sp.get("fit", "inside") == "inside":
        s = min(osz.x / nsz.x, osz.y / nsz.y, osz.z / nsz.z)
        length = nsz.y * s
    else:
        length = osz.y
        s = length / nsz.y
    print("FIT %s: procedural %.3f x %.3f x %.3f m, Rodin at this scale %.3f x %.3f x %.3f m" % (
        name, osz.x, osz.y, osz.z, nsz.x * s, nsz.y * s, nsz.z * s))
    origin = Vector(((mn.x + mx.x) * 0.5, (mn.y + mx.y) * 0.5, mn.z)) * s
    fit = Matrix.Translation(-origin) @ Matrix.Scale(s, 4) @ rot
    return fit, s, length


def classify(name, parts, fit):
    """{part object: role}. Wheels: round side profile on the ground; doors: thin side panels;
    Body: the largest part; every other part also goes into Body ('Body+')."""
    import numpy as np
    sp = spec(name)
    info = []
    for p in parts:
        co = _xform(_coords(p.data), fit @ _raw_mat(p))
        mn, mx = _bbox_np(co)
        info.append((p, mn, mx, mx - mn, (mn + mx) * 0.5, _tris(p.data)))
    roles = {}
    for p, mn, mx, sz, c, t in info:
        key = p.name.rsplit("_", 1)[1]
        if key in sp["parts"]:
            roles[p] = sp["parts"][key]
    # (width up to 1.2 x the diameter: BANG wheels may carry a half-shaft, trimmed later by _trim_wheel)
    wheels = [i for i in info if i[0] not in roles and 0.75 < i[3].y / max(i[3].z, 1e-6) < 1.33
              and i[3].x < 1.2 * i[3].z and i[1].z < 0.12 and i[3].z > 0.4]
    doors = [i for i in info if i[0] not in roles and i not in wheels and i[3].x < 0.35 and i[3].y > 0.5
             and i[3].z > 0.3 and abs(i[4].x) > 0.5 and i[1].z > 0.08]
    # 'barn_rear': the rear doors are the two wings of the back of the box (ambulance): thin in Y, at the tail
    tail_y = min(i[1].y for i in info)
    barn = [i for i in info if sp.get("barn_rear") and i[0] not in roles and i not in wheels and i not in doors
            and i[3].y < 0.25 and i[3].x > 0.4 and i[3].z > 0.6 and i[4].y < tail_y + 0.5 and i[1].z > 0.08]
    for d in barn:
        roles[d[0]] = "Door_R%s" % ("L" if d[4].x < 0 else "R")
    # wheels -> axles by y (front = largest y)
    axles = []
    for w in sorted(wheels, key=lambda i: -i[4].y):
        if axles and abs(axles[-1][0][4].y - w[4].y) < 0.4:
            axles[-1].append(w)
        else:
            axles.append([w])
    for k, axle in enumerate(axles):
        tag = "F" if k == 0 else ("R" if k == len(axles) - 1 else "M")
        for w in axle:
            roles[w[0]] = "Wheel_%s%s" % (tag, "L" if w[4].x < 0 else "R")
    # Side doors. When BANG split off fewer doors than the procedural car has (police: only the rear pair),
    # each door gets the name of the procedural door whose hinge (origin) is nearest to its front edge.
    orig = bpy.data.objects.get(name + "_lowpoly_orig")
    old_hinge = {}
    for d in ("Door_FL", "Door_FR", "Door_RL", "Door_RR"):
        o = _orig_child(orig, d) if orig is not None else None
        if o is not None and not (barn and d.startswith("Door_R")):
            old_hinge[d] = o.location.y
    for side, cond in (("L", lambda i: i[4].x < 0), ("R", lambda i: i[4].x > 0)):
        ds = sorted((d for d in doors if cond(d)), key=lambda i: -i[4].y)
        if barn:
            ds = ds[:1]                    # side doors of a box body: only the cab doors are Door_F*
        names = [n for n in ("Door_F" + side, "Door_R" + side) if n in old_hinge]
        if names and len(ds) <= len(names):
            for d in ds:
                best = min(names, key=lambda n: abs(old_hinge[n] - d[2].y))
                if abs(old_hinge[best] - d[2].y) > 0.45:
                    # the procedural car has no door there (a variant with another body): leave it shut
                    print("   door %s: front edge y %.3f, nearest old hinge %s y %.3f is too far -> Body" % (
                        d[0].name, d[2].y, best, old_hinge[best]))
                    continue
                names.remove(best)
                roles[d[0]] = best
                print("   door %s: front edge y %.3f -> %s (old hinge y %.3f)" % (d[0].name, d[2].y, best, old_hinge[best]))
            continue
        for k, d in enumerate(ds):
            roles[d[0]] = "Door_%s%s" % ("F" if k == 0 else "R", side)
    rest = [i for i in info if i[0] not in roles]
    if rest:
        body = max(rest, key=lambda i: i[5])
        roles[body[0]] = "Body"
        for i in rest:
            if i[0] is not body[0]:
                roles[i[0]] = "Body+"
    print("CLASSIFY %s:" % name)
    for p, mn, mx, sz, c, t in info:
        print("   %-16s %-9s tris=%6d centre=(%.3f, %.3f, %.3f) size=(%.3f, %.3f, %.3f)" % (
            p.name, roles.get(p), t, c.x, c.y, c.z, sz.x, sz.y, sz.z))
    for role, mirror_of in sp.get("glued_wheels", {}).items():
        _extract_glued_wheel(name, roles, fit, role, mirror_of)
    got = sorted(v for v in roles.values() if v.startswith(("Wheel_", "Door_")) and not v.endswith("+"))
    want_w = 4 if len(axles) <= 2 else 2 * len(axles)
    if sum(v.startswith("Wheel_") for v in got) != want_w or len(set(got)) != len(got):
        raise RuntimeError("wheel classification failed for %s: %s" % (name, got))
    if sum(v.startswith("Door_") for v in got) != sp["doors"]:
        print("   WARNING: expected %d doors, BANG gave %s" % (sp["doors"], [v for v in got if v.startswith("Door_")]))
    return roles


def _extract_glued_wheel(name, roles, fit, role, mirror_of):
    """BANG left a wheel inside the body part (taxi): cut the faces inside the mirror image of the opposite
    wheel's cylinder (radius + 2 %) out of the body into their own raw object with the role `role`.
    Temporary objects '<id>_bangx_*' (deleted by build())."""
    import numpy as np
    opp = next(p for p, r in roles.items() if r == mirror_of)
    body = next(p for p, r in roles.items() if r == "Body")
    oc = _xform(_coords(opp.data), fit @ _raw_mat(opp))
    omn, omx = oc.min(0), oc.max(0)
    cy, cz = (omn[1] + omx[1]) * 0.5, (omn[2] + omx[2]) * 0.5
    R = max(omx[1] - omn[1], omx[2] - omn[2]) * 0.5 * 1.02
    x0, x1 = -omx[0] - 0.01, -omn[0] + 0.01
    bc = _xform(_coords(body.data), fit @ _raw_mat(body))
    inside = (bc[:, 0] >= x0) & (bc[:, 0] <= x1) & (np.hypot(bc[:, 1] - cy, bc[:, 2] - cz) < R)
    out = {}
    for tag, keep_wheel in (("body", False), ("wheel", True)):
        me = body.data.copy()
        me.name = "%s_bangx_%s" % (name, tag)
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.verts.ensure_lookup_table()
        kill = [f for f in bm.faces if all(inside[v.index] for v in f.verts) != keep_wheel]
        bmesh.ops.delete(bm, geom=kill, context='FACES')
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new(me.name, me)
        body.users_collection[0].objects.link(ob)
        ob.parent = body.parent
        ob.matrix_basis = body.matrix_basis.copy()
        out[tag] = ob
    bpy.context.view_layer.update()
    del roles[body]
    roles[out["body"]] = "Body"
    roles[out["wheel"]] = role
    print("   GLUED WHEEL %s cut out of %s (mirror of %s, r %.3f): %d tris -> wheel, body keeps %d" % (
        role, body.name, mirror_of, R, _tris(out["wheel"].data), _tris(out["body"].data)))
    return out


def _purge_previous(name, mat_name):
    """Remove leftovers of earlier hyper3d builds of <name> (orphan meshes, the material and its copies)."""
    for me in list(bpy.data.meshes):
        if me.name.startswith(name + "_h3d_") and me.users == 0:
            bpy.data.meshes.remove(me)
    for m in list(bpy.data.materials):
        if base_name(m.name) == mat_name:
            bpy.data.materials.remove(m)


def limit_textures(mat, size=None):
    """Scale the material's image textures down to TEX_MAX (square BANG atlases)."""
    size = size or TEX_MAX
    for img in {n.image for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None}:
        w, h = img.size
        if max(w, h) > size:
            img.scale(size, size)
            if img.packed_file is not None:
                img.pack()                  # else the .blend keeps the 4K PNG bytes
            print("   TEXTURE %s %dx%d -> %dx%d" % (img.name, w, h, size, size))


def _make_material(name, sp, parts):
    src = next(p for p in parts if p.data.materials and p.data.materials[0] is not None).data.materials[0]
    mat = src.copy()
    mat.name = sp["material"]
    mat.use_backface_culling = True
    for img in {n.image for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None}:
        role = _IMG_ROLES.get(base_name(img.name))
        if role:
            target = "T_%s_Rodin_%s" % (_camel(name), role)
            stale = bpy.data.images.get(target)
            if stale is not None and stale is not img and stale.users == 0:
                bpy.data.images.remove(stale)        # left by an earlier build: keep the clean name
            img.name = target
    limit_textures(mat)
    imgs = set()
    for p in parts:
        for m in p.data.materials:
            if m is not None and m.node_tree is not None:
                imgs.update(n.image.name for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None)
    print("MATERIAL %s from %s; images used by all BANG parts: %s" % (mat.name, src.name, sorted(imgs)))
    return mat


# Shading of the decimated parts. The car references are LOW-POLY (flat facets): Rodin stores those facets
# in its normals, and transferring them onto the decimated triangles (the fix for the realistic weapons)
# smears the facet borders across the new triangles -> creases on the hood / doors (sports test
# 2026-11-17: POLYINTERP_NEAREST, POLYINTERP_LNORPROJ and NEAREST_POLYNOR all creased). Smooth-by-angle
# on the decimated mesh keeps the flat panels clean and the facet edges crisp: default for the cars.
# spec 'normals': 'angle' (default, uses spec 'smooth_angle') or a DataTransfer loop mapping such as
# 'POLYINTERP_NEAREST' (smooth 180 + Rodin normals, for a realistic, rounded car).
SMOOTH_ANGLE = 30.0
NORMAL_MAPPING = 'angle'


def _piece(name, raw, fit, target, root, mat, label, mapping=None, smooth_angle=None):
    """One BANG part -> fitted, welded, decimated mesh object (root space), shaded (see SMOOTH_ANGLE)."""
    me = raw.data.copy()
    me.name = "%s_h3d_%s" % (name, label)
    ob = bpy.data.objects.new("%s_h3d_tmp_%s" % (name, label), me)
    root.users_collection[0].objects.link(ob)
    ob.parent = root
    m = fit @ _raw_mat(raw)
    me.transform(m)
    me.materials.clear()
    me.materials.append(mat)
    _clear_custom_normals(ob)
    bm = bmesh.new()
    bm.from_mesh(me)
    v_split = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-6)
    v_weld = len(bm.verts)
    bm.to_mesh(me)
    bm.free()
    me.update()
    hi = bpy.data.objects.new("_h3d_hires_ref", raw.data)
    root.users_collection[0].objects.link(hi)
    bpy.context.view_layer.update()
    hi.matrix_world = root.matrix_world @ m
    t0 = _tris(me)
    try:
        mod = ob.modifiers.new("Decimate", 'DECIMATE')
        mod.decimate_type = 'COLLAPSE'
        mod.ratio = min(1.0, target / float(t0))
        mod.use_collapse_triangulate = True
        G.apply_modifiers(ob)
        mapping = mapping or NORMAL_MAPPING
        if mapping == "angle":
            G.shade_smooth(ob, smooth_angle or SMOOTH_ANGLE)
        else:
            G.shade_smooth(ob, 180.0)
        if mapping not in ("angle", "NONE"):
            dt = ob.modifiers.new("NormalsFromRodin", 'DATA_TRANSFER')
            dt.object = hi
            dt.use_object_transform = True
            dt.use_loop_data = True
            dt.data_types_loops = {'CUSTOM_NORMAL'}
            dt.loop_mapping = mapping
            G.apply_modifiers(ob)
    finally:
        bpy.data.objects.remove(hi, do_unlink=True)
    me = ob.data                                      # apply_modifiers swaps the mesh datablock
    print("   PIECE %-8s %-16s verts %d -> %d welded, tris %d -> %d, custom normals %s" % (
        label, raw.name, v_split, v_weld, t0, _tris(me), me.has_custom_normals))
    return ob


def _join(target, others):
    if not others:
        return target
    with bpy.context.temp_override(active_object=target, object=target, selected_objects=[target] + others,
                                   selected_editable_objects=[target] + others):
        bpy.ops.object.join()
    return target


def _trim_wheel(ob, name, root):
    """BANG sometimes leaves a half-shaft or the whole axle on a wheel (pickup). Keep the faces within the
    tyre width (+ a hub-cap margin on the outer side); the rest goes into a new object that build() joins
    into the Body (static). Returns that object or None."""
    import numpy as np
    me = ob.data
    co = _coords(me)
    mn, mx = co.min(0), co.max(0)
    yc, zc = (mn[1] + mx[1]) * 0.5, (mn[2] + mx[2]) * 0.5
    r = np.hypot(co[:, 1] - yc, co[:, 2] - zc)
    tire = co[r > 0.85 * r.max()]
    t0, t1 = tire[:, 0].min(), tire[:, 0].max()
    outer_left = (t0 + t1) * 0.5 < 0.0
    lo = t0 - (0.04 if outer_left else 0.01)
    hi = t1 + (0.01 if outer_left else 0.04)
    if mn[0] >= lo and mx[0] <= hi:
        return None
    centers = np.array([p.center.x for p in me.polygons])
    if ((centers >= lo) & (centers <= hi)).all():
        return None
    rest = me.copy()
    for m, keep_inside in ((me, True), (rest, False)):
        bm = bmesh.new()
        bm.from_mesh(m)
        kill = [f for f in bm.faces if (lo <= f.calc_center_median().x <= hi) != keep_inside]
        bmesh.ops.delete(bm, geom=kill, context='FACES')
        bm.to_mesh(m)
        bm.free()
        m.update()
    rest.name = "%s_h3d_axle_%s" % (name, short(ob))
    axle = bpy.data.objects.new(rest.name, rest)
    root.users_collection[0].objects.link(axle)
    axle.parent = root
    axle.matrix_basis = ob.matrix_basis.copy()
    print("   TRIM %s: tyre x %.3f..%.3f, kept %d tris, %d tris (half-shaft / axle) -> Body" % (
        short(ob), t0, t1, _tris(me), _tris(rest)))
    return axle


def _cut_box(ob, rel):
    """Delete the Body faces inside a box given relative to the Body bounds (a roof light bar) and cap
    the hole; the cap gets the UV of the roof just behind the box (plain roof colour)."""
    import numpy as np
    fx, fy0, fy1, fz0 = rel
    me = ob.data
    co = _coords(me)
    mn, mx = co.min(0), co.max(0)
    hx = max(abs(mn[0]), abs(mx[0])) * fx
    y0, y1 = mn[1] + fy0 * (mx[1] - mn[1]), mn[1] + fy1 * (mx[1] - mn[1])
    z0 = mn[2] + fz0 * (mx[2] - mn[2])
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = bm.loops.layers.uv.active

    def inside(p, grow=0.0):
        return abs(p.x) < hx + grow and y0 - grow <= p.y <= y1 + grow and p.z > z0 - grow

    kill = [f for f in bm.faces if inside(f.calc_center_median())]
    n_kill = len(kill)
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    # roof sample: the upward face nearest to the point just behind the box at its floor height
    probe = Vector((0.0, y0 - 0.15, z0))
    roof = min((f for f in bm.faces if f.normal.z > 0.7), key=lambda f: (f.calc_center_median() - probe).length)
    roof_uv = sum((l[uv].uv for l in roof.loops), Vector((0.0, 0.0))) / len(roof.loops)
    edges = [e for e in bm.edges if e.is_boundary and all(inside(v.co, 0.08) for v in e.verts)]
    res = bmesh.ops.holes_fill(bm, edges=edges, sides=0)
    caps = res.get("faces", [])
    if caps:
        tri = bmesh.ops.triangulate(bm, faces=caps)
        caps = tri.get("faces", caps)
    for f in caps:
        f.smooth = False
        for l in f.loops:
            l[uv].uv = roof_uv
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.to_mesh(me)
    bm.free()
    me.validate()
    me.update()
    print("   CUT box |x|<%.2f y %.2f..%.2f z>%.2f: %d faces removed, %d cap triangles" % (
        hx, y0, y1, z0, n_kill, len(caps)))


def _set_origin(ob, p):
    """Move the object origin to `p` (root space) without moving the geometry."""
    ob.data.transform(Matrix.Translation(-p))
    ob.location = ob.location + p


def _door_hinge(ob):
    """Side door: front edge (max y), outer skin, bottom. Rear barn door (wider than deep): outer edge
    (min x left / max x right), rear face, bottom - the car code swings both outwards about +Z."""
    import numpy as np
    co = _coords(ob.data)
    size = co.max(0) - co.min(0)
    if size[0] > size[1]:
        left = co[:, 0].mean() < 0
        x = co[:, 0].min() if left else co[:, 0].max()
        return Vector((x, co[:, 1].min(), co[:, 2].min()))
    # lower half of the door only: a mirror on the door (ambulance) must not pull the hinge outwards / forwards
    zmin = co[:, 2].min()
    low = co[co[:, 2] < zmin + 0.5 * (co[:, 2].max() - zmin)]
    ymax = low[:, 1].max()
    front = low[low[:, 1] > ymax - 0.06]
    left = co[:, 0].mean() < 0
    x = front[:, 0].min() if left else front[:, 0].max()
    return Vector((x, ymax, zmin))


def _copy_collision(name, orig, root, new_body):
    """Every Col_* helper of the procedural car (Col_Body, Col_Cabin, Col_Box ...), stretched from its
    Body bounds onto the new Body bounds."""
    import numpy as np
    omn, omx = _orig_bbox(orig, parts={"Body"})
    nmn, nmx = _bbox_np(_coords(new_body.data))
    osz, nsz = omx - omn, nmx - nmn
    inv = orig.matrix_world.inverted()
    out = []
    parts = sorted(short(o) for o in orig.children if o.type == 'MESH' and short(o).startswith("Col_"))
    for part in parts:
        src = _orig_child(orig, part)
        me = src.data.copy()
        me.name = "%s_h3d_%s" % (name, part)
        co = _xform(_coords(me), inv @ src.matrix_world)
        for a in range(1, 3):
            co[:, a] = nmn[a] + (co[:, a] - omn[a]) * (nsz[a] / osz[a])
        co[:, 0] *= nsz[0] / osz[0]              # x: scaled about the centre line
        me.vertices.foreach_set("co", co.reshape(-1))
        me.update()
        ob = bpy.data.objects.new(name + SEP + part, me)
        root.users_collection[0].objects.link(ob)
        ob.parent = root
        ob.hide_render = src.hide_render
        out.append(ob)
        print("   COLLISION %s: %d verts, bounds %s..%s" % (part, len(me.vertices),
              tuple(round(v, 3) for v in co.min(0)), tuple(round(v, 3) for v in co.max(0))))
    return out


def _copy_markers(name, orig, root, new_body):
    """Markers of the procedural car, moved with the same old-Body -> new-Body stretch as the collision
    helpers (the Rodin bodies are up to 30 % wider / taller: a literal copy put the ambulance Siren inside
    the box). Exit_* stay on the ground (z 0). Rotations are kept."""
    omn, omx = _orig_bbox(orig, parts={"Body"})
    nmn, nmx = _bbox_np(_coords(new_body.data))
    osz, nsz = omx - omn, nmx - nmn
    out = []
    for c in sorted(orig.children, key=lambda o: o.name):
        if c.type != 'EMPTY':
            continue
        ob = bpy.data.objects.new(name + SEP + short(c), None)
        ob.empty_display_type = c.empty_display_type
        ob.empty_display_size = c.empty_display_size
        root.users_collection[0].objects.link(ob)
        ob.parent = root
        ob.matrix_parent_inverse = c.matrix_parent_inverse.copy()
        ob.matrix_basis = c.matrix_basis.copy()
        p = c.matrix_basis.translation
        q = Vector([nmn[a] + (p[a] - omn[a]) * (nsz[a] / osz[a]) for a in range(3)])
        q.x = p.x * (nsz[0] / osz[0])          # x: scaled about the centre line (old bodies are not symmetric)
        if short(c).startswith("Exit_"):
            q.z = p.z
        ob.location = q
        out.append("%s %s->%s" % (short(c), tuple(round(v, 2) for v in p), tuple(round(v, 2) for v in q)))
    return out


# Hyper3D people in the Rodin cabins (gta/tests/chr_car_fit.gd, CharacterVisual.VISUAL_SCALE 0.9): the
# bodies are closed shells with opaque windows, only the outer skin counts. 'dy' moves every Seat_* (metres,
# + = up); 'pedals' = the Pedals marker (right-ankle target of the seated_car pose) relative to Seat_Driver
# after the move, in Godot seat space (y up, z - = forward). The car code reads it (vehicle_base.get_pedal_pos)
# and uses the same offset for every seat.
SEAT_FIT = {
    "pickup": {"dy": 0.20, "pedals": (-0.09, -0.60)},
    "muscle": {"dy": 0.0, "pedals": (-0.12, -0.84)},
    "suv": {"dy": 0.0, "pedals": (-0.15, -0.84)},
    "ambulance": {"dy": 0.0, "pedals": (-0.03, -0.60)},
    "firetruck": {"dy": 0.0, "pedals": (-0.33, -0.52)},
    "police_cruiser": {"dy": -0.11, "pedals": (-0.09, -0.92)},
    "taxi": {"dy": 0.0, "pedals": (-0.12, -0.60)},
    "sports": {"dy": -0.10, "pedals": (0.03, -0.60)},
    # variants (old cars on a Rodin donor body)
    "sedan": {"dy": 0.0, "pedals": (-0.21, -0.92)},
    "van": {"dy": 0.12, "pedals": (-0.12, -0.60)},
    "box_truck": {"dy": 0.0, "pedals": (-0.33, -0.44)},
    "swat_van": {"dy": 0.0, "pedals": (-0.33, -0.60)},
    # the compact (sports body shrunk into the old compact box: outer roof 0.74 m over the seat) cannot
    # take a 0.9-scale person at any seat height - best effort: seat as low as the hips allow
    "compact": {"dy": -0.05, "pedals": (-0.06, -0.60)},
}


def apply_seat_fit(name):
    """SEAT_FIT[name] onto the built car: Seat_* moved by dy from their copied height (kept in the custom
    property 'seat_z0', so it can be re-applied), Pedals marker (re)created in front of Seat_Driver."""
    fit = SEAT_FIT.get(name)
    root = bpy.data.objects.get(name)
    if fit is None or root is None:
        return None
    seats = [o for o in root.children if short(o).startswith("Seat_")]
    for o in seats:
        if "seat_z0" not in o:
            o["seat_z0"] = float(o.location.z)
        o.location.z = float(o["seat_z0"]) + fit.get("dy", 0.0)
    sd = bpy.data.objects.get(name + SEP + "Seat_Driver")
    pd = bpy.data.objects.get(name + SEP + "Pedals")
    if "pedals" in fit and sd is not None:
        if pd is None:
            pd = bpy.data.objects.new(name + SEP + "Pedals", None)
            pd.empty_display_type = 'PLAIN_AXES'
            pd.empty_display_size = 0.1
            root.users_collection[0].objects.link(pd)
            pd.parent = root
            pd.matrix_parent_inverse = sd.matrix_parent_inverse.copy()
        y, z = fit["pedals"]
        # Godot seat space (y up, -z forward) -> Blender (z up, +y forward)
        pd.location = sd.location + Vector((0.0, -z, y))
    bpy.context.view_layer.update()
    return {"seats": {short(o): round(o.location.z, 3) for o in seats},
            "pedals": tuple(round(v, 3) for v in pd.location) if pd is not None else None}


def symmetrize_wheels(name, source=None):
    """Left / right wheels of each axle made exact mirror images: positions averaged, and the wheel of the
    `source` side (spec 'wheel_source', default 'L') mirrored onto the other side. The car code takes the
    wheel positions AND radii / widths from the model; BANG pairs differ by ~1 mm, which was enough to make
    sports / muscle / police_cruiser pull under power or braking in veh_drive."""
    source = source or spec(name).get("wheel_source", "L")
    root = bpy.data.objects[name]
    wheels = {short(o): o for o in root.children if short(o).startswith("Wheel_")}
    for axle in ("F", "M", "R"):
        l, r = wheels.get("Wheel_%sL" % axle), wheels.get("Wheel_%sR" % axle)
        if l is None or r is None:
            continue
        x = (abs(l.location.x) + abs(r.location.x)) * 0.5
        y = (l.location.y + r.location.y) * 0.5
        z = (l.location.z + r.location.z) * 0.5
        print("   WHEELS %s: L %s R %s -> x +-%.4f y %.4f z %.4f, mirrored from %s" % (
            axle, tuple(round(v, 4) for v in l.location), tuple(round(v, 4) for v in r.location), x, y, z, source))
        l.location = (-x, y, z)
        r.location = (x, y, z)
        src, dst = (l, r) if source == "L" else (r, l)
        me = src.data.copy()
        me.transform(Matrix.Scale(-1.0, 4, (1.0, 0.0, 0.0)))
        me.flip_normals()
        old = dst.data
        me.name = old.name
        dst.data = me
        if old.users == 0:
            bpy.data.meshes.remove(old)
        dst.data.name = "%s_h3d_%s" % (name, short(dst))
        # the car code measures the radius as max(length, height) / 2 of the wheel bounds: put the axle at
        # exactly that height so the physics ride height equals the modelled one (taxi: 4 mm / 1 cm off)
        mn, mx = _bbox_np(_coords(src.data))
        rad = max(mx[1] - mn[1], mx[2] - mn[2]) * 0.5
        l.location.z = r.location.z = rad
        print("      axle %s: radius %.4f (centre z was %.4f)" % (axle, rad, z))


def hide_helpers(name):
    """Body_LOD1 / Col_* hidden in the viewport and in renders, as on the procedural cars
    (G.export_glb unhides them for the export)."""
    for o in bpy.data.objects[name].children:
        if short(o) == "Body_LOD1" or short(o).startswith("Col_"):
            o.hide_render = True
            o.hide_set(True)


def lost(name):
    """{part or material: reason} of the procedural car that the Rodin car does not have."""
    orig = bpy.data.objects.get(name + "_lowpoly_orig")
    root = bpy.data.objects.get(name)
    if orig is None or root is None:
        return {}
    have = {short(o) for o in root.children}
    out = {}
    for o in orig.children:
        sn = short(o)
        if sn in have:
            continue
        out[sn] = next((r for k, r in LOST_REASONS if sn.startswith(k)), "not in the BANG split")
    om = {m.name for o in orig.children_recursive if o.type == 'MESH' and not short(o).startswith("Col_")
          for m in o.data.materials if m is not None}
    nm = {m.name for o in root.children_recursive if o.type == 'MESH' for m in o.data.materials if m is not None}
    for m in sorted(om - nm):
        out["material " + m] = next((r for k, r in LOST_MATERIALS if m.startswith(k)),
                                    "baked into the Rodin texture (no own material)")
    return out


def build(name):
    """Fit the Rodin BANG car <name> to the vehicle contract (see module docstring)."""
    import numpy as np
    sp = spec(name)
    G.object_mode()
    cur = bpy.data.objects.get(name)
    if cur is not None and cur.get("gta_author") == AUTHOR:
        orig = bpy.data.objects.get(name + "_lowpoly_orig")
        if orig is None:
            raise RuntimeError("kept procedural model %s_lowpoly_orig is missing" % name)
    else:
        orig = keep_original(name)
    parts = import_raw(name)
    if bpy.data.objects.get(name) is not None:            # previous hyper3d build
        G.delete_hierarchy(name)
    _purge_previous(name, sp["material"])
    fit, s, length = fit_matrix(name, parts)
    roles = classify(name, parts, fit)

    root = bpy.data.objects.new(name, None)
    root.empty_display_type = 'PLAIN_AXES'
    root.empty_display_size = 0.5
    bpy.data.collections[orig["hyper3d_home_coll"]].objects.link(root)
    root.location = Vector(orig["hyper3d_home_slot"])
    root["gta_author"] = AUTHOR
    root["hyper3d_generation"] = sp["generation_id"]
    root["hyper3d_bang"] = sp["bang_id"]
    root["hyper3d_source"] = sp["src"].replace("\\", "/")
    bpy.context.view_layer.update()
    mat = _make_material(name, sp, parts)
    print("FIT %s: scale=%.5f length=%.3f" % (name, s, length))

    shade = dict(mapping=sp["normals"], smooth_angle=sp["smooth_angle"])
    built = {}
    axles = []                                         # half-shafts / axles cut off the wheels -> Body
    groups = {}                                        # 'Wheel_FR+' (spec 'parts') joins into Wheel_FR
    for p, r in roles.items():
        if r.startswith(("Wheel_", "Door_")):
            groups.setdefault(r.rstrip("+"), []).append(p)
    for r in sorted(groups):
        ps = sorted(groups[r], key=lambda p: roles[p].endswith("+"))
        budget = BUDGET_WHEEL if r.startswith("Wheel_") else BUDGET_DOOR
        raw_t = [_tris(p.data) for p in ps]
        obs = [_piece(name, p, fit, budget * t / float(sum(raw_t)), root, mat, r if i == 0 else "%s%d" % (r, i), **shade)
               for i, (p, t) in enumerate(zip(ps, raw_t))]
        ob = _join(obs[0], obs[1:])
        if r.startswith("Wheel_"):
            ax = _trim_wheel(ob, name, root)
            if ax is not None:
                axles.append(ax)
            mn, mx = _bbox_np(_coords(ob.data))
            _set_origin(ob, (mn + mx) * 0.5)
        else:
            _set_origin(ob, _door_hinge(ob))
        ob.name = name + SEP + r
        ob.data.name = "%s_h3d_%s" % (name, r)
        built[r] = ob

    # Body = the largest part + the extra parts (+ cut-off axles), budget shared by their raw tri counts
    body_parts = [p for p, r in roles.items() if r in ("Body", "Body+")]
    body_parts.sort(key=lambda p: roles[p] != "Body")
    raw_t = [_tris(p.data) for p in body_parts]
    budget = BUDGET_BODY - sum(_tris(a.data) for a in axles)
    pieces = [_piece(name, p, fit, budget * t / float(sum(raw_t)), root, mat, "Body" if i == 0 else "Body%d" % i,
                     **shade) for i, (p, t) in enumerate(zip(body_parts, raw_t))]
    body = _join(pieces[0], pieces[1:] + axles)
    body.name = name + SEP + "Body"
    body.data.name = name + "_h3d_Body"
    built["Body"] = body
    if sp.get("cut") == "lightbar":
        _cut_box(body, LIGHTBARS[sp["donor"]])

    symmetrize_wheels(name)

    # Body_LOD1 = Body + doors, decimated to LOD_RATIO of the Body (shaded like the Body; with
    # transferred normals ('normals' = a loop mapping) it takes them from the full Body)
    lod_src = [built["Body"]] + [o for r, o in built.items() if r.startswith("Door_")]
    copies = []
    for o in lod_src:
        c = o.copy()
        c.data = o.data.copy()
        root.users_collection[0].objects.link(c)
        copies.append(c)
    lod = _join(copies[0], copies[1:])
    lod.name = name + SEP + "Body_LOD1"
    lod.data.name = name + "_h3d_Body_LOD1"
    _clear_custom_normals(lod)
    t0 = _tris(lod.data)
    mod = lod.modifiers.new("Decimate", 'DECIMATE')
    mod.decimate_type = 'COLLAPSE'
    mod.ratio = min(1.0, LOD_RATIO * _tris(body.data) / float(t0))
    mod.use_collapse_triangulate = True
    G.apply_modifiers(lod)
    if sp["normals"] in ("angle", "NONE"):
        G.shade_smooth(lod, sp["smooth_angle"] if sp["normals"] == "angle" else 180.0)
    else:
        G.shade_smooth(lod, 180.0)
        dt = lod.modifiers.new("NormalsFromBody", 'DATA_TRANSFER')
        dt.object = body
        dt.use_object_transform = True
        dt.use_loop_data = True
        dt.data_types_loops = {'CUSTOM_NORMAL'}
        dt.loop_mapping = 'POLYINTERP_NEAREST'
        G.apply_modifiers(lod)
    lod.data.validate()                                # collapse can leave degenerate faces (box_truck)
    print("   LOD1 tris %d -> %d (Body %d)" % (t0, _tris(lod.data), _tris(body.data)))

    _copy_collision(name, orig, root, body)
    markers = _copy_markers(name, orig, root, body)
    bpy.context.view_layer.update()
    seat_fit = apply_seat_fit(name)
    if seat_fit:
        markers.append("seat fit %s" % seat_fit)
    hide_helpers(name)
    print("BUILT %s: children=%s" % (name, sorted(short(o) for o in root.children)))
    print("   markers copied: %s" % markers)
    for k, v in sorted(lost(name).items()):
        print("   LOST %-22s %s" % (k, v))
    for o in [o for o in bpy.data.objects if o.name.startswith(name + "_bangx_")]:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if me.users == 0:
            bpy.data.meshes.remove(me)
    compare(name)
    return root


def compare(name):
    """Print new vs procedural: body bounds, wheel centres / radii, wheelbase, track, door hinges."""
    root = bpy.data.objects[name]
    orig = bpy.data.objects[name + "_lowpoly_orig"]

    def wheels(r, prefix):
        out = {}
        for o in r.children:
            sn = short(o)
            if o.type == 'MESH' and sn.startswith("Wheel_"):
                mn, mx = _bbox_np(_xform(_coords(o.data), o.matrix_local))
                c = (mn + mx) * 0.5
                out[sn] = (c, max(mx.y - mn.y, mx.z - mn.z) * 0.5, mx.x - mn.x)
        return out

    nmn, nmx = _bbox_np(_coords(bpy.data.objects[name + SEP + "Body"].data))
    omn, omx = _orig_bbox(orig, parts={"Body"})
    print("COMPARE %s (new | procedural)" % name)
    print("   Body x %.3f..%.3f | %.3f..%.3f   y %.3f..%.3f | %.3f..%.3f   z %.3f..%.3f | %.3f..%.3f" % (
        nmn.x, nmx.x, omn.x, omx.x, nmn.y, nmx.y, omn.y, omx.y, nmn.z, nmx.z, omn.z, omx.z))
    print("   Body size %.3f x %.3f x %.3f | %.3f x %.3f x %.3f" % (
        nmx.x - nmn.x, nmx.y - nmn.y, nmx.z - nmn.z, omx.x - omn.x, omx.y - omn.y, omx.z - omn.z))
    nw, ow = wheels(root, name), wheels(orig, orig.name)
    for k in sorted(set(nw) | set(ow)):
        a, b = nw.get(k), ow.get(k)
        fa = "(%.3f, %.3f, %.3f) r%.3f w%.3f" % (a[0].x, a[0].y, a[0].z, a[1], a[2]) if a else "-"
        fb = "(%.3f, %.3f, %.3f) r%.3f w%.3f" % (b[0].x, b[0].y, b[0].z, b[1], b[2]) if b else "-"
        print("   %-9s %s | %s" % (k, fa, fb))
    for lab, w in (("new", nw), ("procedural", ow)):
        if "Wheel_FL" in w and "Wheel_RL" in w:
            wb = w["Wheel_FL"][0].y - w["Wheel_RL"][0].y
            tf = w["Wheel_FR"][0].x - w["Wheel_FL"][0].x
            tr = w["Wheel_RR"][0].x - w["Wheel_RL"][0].x
            print("   %-10s wheelbase %.3f  track front %.3f rear %.3f" % (lab, wb, tf, tr))
    for d in ("Door_FL", "Door_FR", "Door_RL", "Door_RR"):
        a = bpy.data.objects.get(name + SEP + d)
        b = _orig_child(orig, d)
        if a or b:
            print("   %-9s hinge %s | %s" % (d, tuple(round(v, 3) for v in a.location) if a else "-",
                                           tuple(round(v, 3) for v in b.location) if b else "-"))


def preview(names, out_name, views=("three_quarter", "rear_quarter", "side", "top"), res=520, color_type='TEXTURE',
            cavity=False, margin=1.08):
    """G.preview with the Workbench colour taken from the image textures (the Rodin cars have no flat
    material colours, G.preview would draw them grey). Same isolation / restore rules as G.preview."""
    import numpy as np
    G.object_mode()
    if isinstance(names, str):
        names = [names]
    scene = bpy.context.scene
    objs = set()
    for n in names:
        objs.update(G.children_of(bpy.data.objects[n]))
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in objs if o.type == 'MESH' and not o.hide_render for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center, radius = (mn + mx) / 2, max((mx - mn).length / 2, 0.05)
    r, sh = scene.render, scene.display.shading
    saved = dict(engine=r.engine, rx=r.resolution_x, ry=r.resolution_y, pct=r.resolution_percentage,
                 path=r.filepath, fmt=r.image_settings.file_format, cam=scene.camera, transparent=r.film_transparent)
    keys = ("light", "color_type", "show_cavity", "show_shadows", "show_object_outline", "background_type",
            "background_color")
    saved_sh = {}
    for k in keys:
        try:
            v = getattr(sh, k)
            saved_sh[k] = tuple(v) if k == "background_color" else v
        except Exception:
            pass
    hidden = [o for o in scene.objects if o not in objs and not o.hide_render]
    for o in hidden:
        o.hide_render = True
    cam_data = bpy.data.cameras.new("_h3d_preview_cam")
    cam = bpy.data.objects.new("_h3d_preview_cam", cam_data)
    scene.collection.objects.link(cam)
    tmp_paths, tiles = [], []
    out_path = os.path.join(G.PREVIEW_DIR, out_name + ".png")
    try:
        r.engine = 'BLENDER_WORKBENCH'
        for k, v in (("light", 'STUDIO'), ("color_type", color_type), ("show_cavity", cavity),
                     ("show_shadows", False), ("show_object_outline", True), ("background_type", 'VIEWPORT'),
                     ("background_color", (0.20, 0.22, 0.26))):
            try:
                setattr(sh, k, v)
            except Exception:
                pass
        r.resolution_x = r.resolution_y = res
        r.resolution_percentage = 100
        r.film_transparent = False
        r.image_settings.file_format = 'PNG'
        scene.camera = cam
        cam_data.type = 'ORTHO'
        cam_data.ortho_scale = radius * 2 * margin
        cam_data.clip_start = 0.01
        cam_data.clip_end = radius * 12 + 50
        for i, vname in enumerate(views):
            d = Vector(G._VIEW_DIRS[vname] if isinstance(vname, str) else vname).normalized()
            cam.location = center + d * radius * 4.0
            cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
            tmp = os.path.join(G.PREVIEW_DIR, "_tmp_h3d_%s_%d.png" % (re.sub(r'[^A-Za-z0-9_]', '_', out_name), i))
            r.filepath = tmp
            bpy.ops.render.render(write_still=True)
            tmp_paths.append(tmp)
            img = bpy.data.images.load(tmp, check_existing=False)
            arr = np.empty(res * res * 4, dtype=np.float32)
            img.pixels.foreach_get(arr)
            tiles.append(arr.reshape(res, res, 4))
            bpy.data.images.remove(img)
        cols = 2 if len(tiles) > 1 else 1
        rows = (len(tiles) + cols - 1) // cols
        sheet = np.zeros((rows * res, cols * res, 4), dtype=np.float32)
        sheet[..., 3] = 1.0
        for i, t in enumerate(tiles):
            rr, cc = rows - 1 - (i // cols), i % cols
            sheet[rr * res:(rr + 1) * res, cc * res:(cc + 1) * res, :] = t
        out = bpy.data.images.new("_h3d_preview_sheet", cols * res, rows * res, alpha=False)
        out.pixels.foreach_set(sheet.ravel())
        out.filepath_raw = out_path
        out.file_format = 'PNG'
        out.save()
        bpy.data.images.remove(out)
    finally:
        for o in hidden:
            o.hide_render = False
        bpy.data.objects.remove(cam, do_unlink=True)
        bpy.data.cameras.remove(cam_data)
        scene.camera = saved["cam"]
        r.engine = saved["engine"]
        r.resolution_x, r.resolution_y, r.resolution_percentage = saved["rx"], saved["ry"], saved["pct"]
        r.filepath, r.film_transparent = saved["path"], saved["transparent"]
        r.image_settings.file_format = saved["fmt"]
        for k, v in saved_sh.items():
            try:
                setattr(sh, k, v)
            except Exception:
                pass
        for t in tmp_paths:
            try:
                os.remove(t)
            except Exception:
                pass
    print("PREVIEW_SAVED:", out_path)
    return out_path


def dump_points(name, path, n=60000, seed=3):
    """Side / top comparison aid: sampled vertices (root space) of the new car and the procedural car
    plus wheel circles -> .npz (new, old, wheels_new, wheels_old: rows x, y, z, r)."""
    import numpy as np
    rng = np.random.default_rng(seed)

    def cloud(r):
        pts, wh = [], []
        inv = r.matrix_world.inverted()
        for o in r.children_recursive:
            if o.type != 'MESH':
                continue
            sn = short(o)
            if sn.startswith(("Col_", "Mod_")) or sn == "Body_LOD1" or o.hide_render:
                continue
            co = _xform(_coords(o.data), inv @ o.matrix_world)
            pts.append(co)
            if sn.startswith("Wheel_"):
                mn, mx = co.min(0), co.max(0)
                c = (mn + mx) * 0.5
                wh.append([c[0], c[1], c[2], max(mx[1] - mn[1], mx[2] - mn[2]) * 0.5])
        p = np.concatenate(pts)
        return p[rng.choice(len(p), min(n, len(p)), replace=False)], np.array(wh)

    a, wa = cloud(bpy.data.objects[name])
    b, wb = cloud(bpy.data.objects[name + "_lowpoly_orig"])
    np.savez(path, new=a, old=b, wheels_new=wa, wheels_old=wb)
    print("POINTS saved", path)


def export(name):
    """validate -> GLB gta/generated/models/vehicles/<id>.glb (replaces the procedural file) -> clean names."""
    import json
    import struct
    root = bpy.data.objects.get(name)
    if root is None or root.get("gta_author") != AUTHOR:
        raise RuntimeError("%r is not a hyper3d model" % name)
    info = G.validate(name)
    path = K.export_glb(name, "vehicles/%s.glb" % name)
    with open(path, "rb") as f:
        data = f.read()
    clen = struct.unpack_from("<I", data, 12)[0]
    js = json.loads(data[20:20 + clen].decode("utf-8"))
    print("GLB %s: nodes=%s materials=%s images=%s" % (
        name, [n.get("name") for n in js.get("nodes", [])], [m.get("name") for m in js.get("materials", [])],
        [i.get("name") for i in js.get("images", [])]))
    info["path"] = path
    return info
