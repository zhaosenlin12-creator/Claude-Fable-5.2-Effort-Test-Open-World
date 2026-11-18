"""hyper3d_animals.py - Hyper3D Rodin animals for Halcyon Bay (EXPERIMENT, branch hyper3d-models).

NOT part of the Fable 5.2 benchmark build (the benchmark prompt forbids external 3D generation).
Replaces the procedural animals of tools/blender/assets/nature_animals.py by Rodin generations split
into rigid parts by Rodin BANG, on the SAME part contract (docs/NATURE_ANIMALS.md section 3): no
armature, sibling part meshes under the root '<id>' with their origins on the joints, facing -Z in
Godot (Blender +Y), real-world scale, feet on y = 0 (fish centred), animal's left = -X.

Run inside ONE execute_blender_code call:

    import sys, importlib
    P = r"G:\\YouTube\\Fable 5.2 Effort Test GTA\\Ultracode\\tools\\blender"
    for p in (P, P + r"\\assets"):
        if p not in sys.path: sys.path.append(p)
    import gta_bl as G; importlib.reload(G)
    import hyper3d_animals as HA; importlib.reload(HA)
    G.assert_master()
    HA.build("dog"); HA.export("dog"); HA.write_manifest(); G.save()

What build(<id>) does:
1. imports the BANG GLB (qa/hyper3d_raw/<id>/<id>_bang_pbr.glb), welds every piece (UV-seam split
   vertices), turns the animal to face +Y, assigns the pieces to the contract parts (geometry rules or
   the spec's 'roles'), optionally cuts pieces by planes / loose parts (spec 'cuts'),
2. scales it to the OLD manifest size (land: height at the withers = old shoulder_height, birds: wing
   span, fish: length), feet on z = 0 (fish: centred),
3. decimates every part to its share of the triangle budget (weld BEFORE decimation), closes the open
   cut holes, smooth-by-angle shading,
4. pivots = centroid of the part's contact zone with the Body (neck base, shoulder / hip, tail root,
   wing / fin root), left / right pairs mirrored exactly,
5. adds a textured "ball joint" (low-poly sphere at the pivot, UVs from the nearest surface) to every
   moving part so that swinging a leg / the head never opens a gap,
6. builds '<id>' -> '<id>:Body', '<id>:Head', ... (origins on the pivots), one material
   M_<Id>_Rodin with the textures scaled to TEX.
"""
import bpy
import bmesh
import json
import math
import os
from mathutils import Vector, Matrix
from mathutils.kdtree import KDTree

import gta_bl as G

AUTHOR = "hyper3d"
COLL = "Animals"
RAW_COLL = "HYPER3D_RAW"
ORIG_COLL = "HYPER3D_ORIGINALS"
ORIG_LIFT = Vector((0.0, 0.0, 30.0))
SEP = ":"
SMOOTH_ANGLE = 35.0
OLD_MANIFEST = os.path.join(G.PROJECT_DIR, "qa", "original_models", "animals", "manifest_animals.json")
MANIFEST = os.path.join(G.MODELS_DIR, "animals", "manifest_animals.json")

ORDER = ["deer", "boar", "coyote", "dog", "cat", "rabbit", "cow", "seagull", "pigeon", "fish_small", "shark"]
LAND = ("Body", "Head", "Leg_FL", "Leg_FR", "Leg_RL", "Leg_RR", "Tail")
BIRD = ("Body", "Head", "Wing_L", "Wing_R", "Tail", "Legs")
FISH = ("Body", "Tail", "Fin_L", "Fin_R")
PARTS = {"land": LAND, "bird": BIRD, "fish": FISH}
# share of the triangle budget per part (the ball joints take the rest)
SHARE = {
    "land": {"Body": 0.40, "Head": 0.25, "Leg_FL": 0.055, "Leg_FR": 0.055, "Leg_RL": 0.055, "Leg_RR": 0.055, "Tail": 0.05},
    "bird": {"Body": 0.34, "Head": 0.18, "Wing_L": 0.16, "Wing_R": 0.16, "Tail": 0.07, "Legs": 0.05},
    "fish": {"Body": 0.58, "Tail": 0.18, "Fin_L": 0.08, "Fin_R": 0.08},
}
BANG_INSTRUCTION = {
    "land": ("body, head, tail, front left leg, front right leg, rear left leg, rear right leg", 7),
    "bird": ("body, head, left wing, right wing, tail, legs", 6),
    "fish": ("body, tail, left fin, right fin", 4),
}
RODIN = {"ref": "rodin_generate Gen-2.5-High, texture_delight, refs Animals/%s main + opposite",
         "text": "rodin_generate Gen-2.5-High, texture_delight, text prompt (no images)"}

SPECS = {
    "dog": {"kind": "land", "source": "ref", "generation_id": "165ba409-1f21-4e76-b179-49b0405e1d56",
            "bang_id": "fc3d5b1d-2051-4ce8-97c9-4e2c858f4e07", "budget": 5600, "tex": 1024},
    "cow": {"kind": "land", "source": "ref", "generation_id": "7a71c547-91ed-4f01-8751-6b4084a2bfca", "bang_id": "c3c4c03a-aac0-484b-a6c2-e5604dd6538b", "budget": 5600, "tex": 1024},
    # BANG: 6 pieces, the tail stayed in the body -> cut off by a plane at the rump; neck moved to the head
    "deer": {"kind": "land", "source": "ref", "generation_id": "3465ebaf-35fa-4703-91ba-3a4ccfe62bce", "bang_id": "68d5c723-0336-4d17-84fd-a50dfefb2f00", "budget": 5600, "tex": 1024,
             "roles": {"root.2": "Body", "root.3": "Head", "root.0": "Leg_FR", "root.4": "Leg_FL", "root.1": "Leg_RR", "root.5": "Leg_RL"},
             "split": [{"from": "Body", "to": "Tail", "point": [0.07, 0.55], "normal": [-1.0, 0.0], "zmin": 0.45},
                       # the neck goes with the head (pivot at the neck base: the deer can graze)
                       {"from": "Body", "to": "Head", "point": [0.80, 0.60], "normal": [0.6, 0.8], "zmin": 0.45}]},
    # BANG: the left hind leg stayed glued in the body (to the ground), its thigh came out as 2 fragments
    "boar": {"kind": "land", "source": "ref", "generation_id": "831a5f96-ede3-4e46-8bf6-dd06ae9d3513", "bang_id": "0ffffb4f-748e-40e1-ac72-c8479f64080b", "budget": 5600, "tex": 1024,
             "roles": {"root.7": "Body", "root.4": "Body", "root.5": "Body", "root.2": "Head", "root.3": "Tail",
                       "root.0": "Leg_FR", "root.8": "Leg_FL", "root.1": "Leg_RR"},
             "mirror": {"Leg_RL": "Leg_RR"}},
    "cat": {"kind": "land", "source": "text", "generation_id": "2ce0e28f-18a9-4533-bd56-626f98c14efb", "bang_id": "54e2d95b-e813-4ad5-991f-18e71aeca77f", "budget": 5600, "tex": 512},
    # BANG: 5 pieces - head + neck and the left foreleg stayed in the body
    "coyote": {"kind": "land", "source": "text", "generation_id": "d269c86c-de13-4347-a522-11f2e54b2081", "bang_id": "04d9dde0-8421-47b5-947b-e2580960ff7d", "budget": 5600, "tex": 1024,
               "roles": {"root.0": "Body", "root.3": "Tail", "root.2": "Leg_FR", "root.1": "Leg_RR", "root.4": "Leg_RL"},
               "flip": True, "mirror": {"Leg_FL": "Leg_FR"},
               "split": [{"from": "Body", "to": "Head", "point": [0.72, 0.60], "normal": [0.7, 0.7], "zmin": 0.42}]},
    # BANG: 9 pieces - head, ears and forelegs in the body, the hind legs in 6 bits -> everything but the
    # tail joined and re-cut: head by a plane, legs = below 28 % of the height by quadrant
    "rabbit": {"kind": "land", "source": "text", "generation_id": "3ef688ff-1f8d-4aa1-9c05-51ce2467f408", "bang_id": "d4fd217e-d5cc-47e9-8c11-b4b76b4ef093", "budget": 5600, "tex": 512,
               "roles": {"root.4": "Body", "root.0": "Body", "root.1": "Body", "root.2": "Body", "root.3": "Body", "root.6": "Body",
                         "root.7": "Body", "root.8": "Body", "root.5": "Tail"},
               "flip": True,
               "split": [{"from": "Body", "to": "Head", "point": [0.60, 0.56], "normal": [0.35, 0.94]}],
               "legs_below": {"z": 0.28, "y_mid": 0.55}},
    # generated upright (body along Z, seen from above); BANG: head left in the body, tail fan in 3, legs in 2
    "seagull": {"kind": "bird", "source": "text", "generation_id": "acef6248-0937-4562-9cde-3c794b7e4372", "bang_id": "e96ab8fe-68b4-4d7b-9e5a-e23c2c3a7abd", "budget": 2800, "tex": 512,
                "rot": [("X", 90.0), ("Z", 180.0)], "flip": False,
                "roles": {"root.4": "Body", "root.0": "Wing_R", "root.8": "Wing_L", "root.2": "Tail", "root.3": "Tail", "root.6": "Tail",
                          "root.1": "Legs", "root.7": "Legs"},
                "split": [{"from": "Body", "to": "Head", "point": [0.70, 0.5], "normal": [1.0, 0.0]}]},
    # generated upright like the seagull; BANG: 3 pieces (both wings in one, body with head and feet, tail)
    "pigeon": {"kind": "bird", "source": "text", "generation_id": "f4df97cd-f443-44bd-b8b4-78c39e369576", "bang_id": "6a9f7cce-0971-405e-8da1-f8f4d47e966b", "budget": 2800, "tex": 512,
               "rot": [("X", 90.0), ("Z", 180.0)], "flip": False,
               "roles": {"root.0": "Wing_R", "root.1": "Body", "root.2": "Tail"},
               "split": [{"from": "Wing_R", "to": "Wing_L", "point": [0.5, 0.5, 0.5], "normal": [-1.0, 0.0, 0.0]},
                         {"from": "Body", "to": "Head", "point": [0.70, 0.5], "normal": [1.0, 0.0]},
                         {"from": "Body", "to": "Legs", "point": [0.5, 0.30, 0.22], "normal": [0.0, -0.7, -0.7]}]},
    # BANG: the whole fish in one piece + a pelvic fin -> tail cut at the peduncle, pectorals = beyond the body
    "fish_small": {"kind": "fish", "source": "text", "generation_id": "0525f38d-ceb1-41d0-b0f4-ebb7ef1da70a", "bang_id": "9d5b0f0c-a0e8-4fd1-961b-203a4feeadfe", "budget": 480, "tex": 256,
                   "balls": False, "flip": True, "close_holes": False,
                   "roles": {"root.0": "Body", "root.1": "Body"},
                   "split": [{"from": "Body", "to": "Tail", "point": [0.5, 0.24, 0.5], "normal": [0.0, -1.0, 0.0]},
                             {"from": "Body", "to": "Fin_L", "point": [0.22, 0.5, 0.5], "normal": [-1.0, 0.0, 0.0]},
                             {"from": "Body", "to": "Fin_R", "point": [0.78, 0.5, 0.5], "normal": [1.0, 0.0, 0.0]}]},
    "shark": {"kind": "fish", "source": "text", "generation_id": "bc8cecbd-6a46-490e-a33a-4fc82d25fa6d", "bang_id": "a061b6b3-4ccf-417a-856f-1c74876a2568", "budget": 4700, "tex": 1024},
}
_IMG_ROLES = {"texture_diffuse": "BaseColor", "texture_normal": "Normal",
              "texture_metallic-texture_roughness": "MetalRough"}


def spec(name):
    s = dict(SPECS[name])
    s.setdefault("src", os.path.join("qa", "hyper3d_raw", name, name + "_bang_pbr.glb"))
    s.setdefault("material", "M_%s_Rodin" % _camel(name))
    s.setdefault("slot", ORDER.index(name))
    s.setdefault("balls", True)
    s.setdefault("rodin", RODIN[s["source"]] % name if s["source"] == "ref" else RODIN["text"])
    s["bang"] = "rodin_generate_bang High, strength %d, '%s'" % (BANG_INSTRUCTION[s["kind"]][1], BANG_INSTRUCTION[s["kind"]][0])
    return s


def old_entry(name):
    with open(OLD_MANIFEST, encoding="utf-8") as f:
        for e in json.load(f)["animals"]:
            if e["id"] == name:
                return e
    raise KeyError(name)


def _camel(name):
    return "".join(p.capitalize() for p in name.split("_"))


def _coll(name):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    return c


def _np(me):
    import numpy as np
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def _tris(me):
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def _g(v):
    """Blender (x, y, z) -> Godot (x, z, -y), rounded."""
    return [round(v[0], 4), round(v[2], 4), round(-v[1], 4) + 0.0]


# ------------------------------------------------------------------------------------------------
# keeping / restoring the procedural model
# ------------------------------------------------------------------------------------------------
def keep_original(name):
    """Rename the procedural root '<id>' (children '<id>_<Part>') to '<id>_lowpoly_orig' and park it
    in HYPER3D_ORIGINALS, ORIG_LIFT above its slot."""
    orig_name = name + "_lowpoly_orig"
    orig = bpy.data.objects.get(orig_name)
    if orig is not None:
        return orig
    old = bpy.data.objects.get(name)
    if old is None:
        return None
    if old.get("gta_author") == AUTHOR:
        raise RuntimeError("%r is already a hyper3d model and no original is kept" % name)
    old["hyper3d_home_coll"] = old.users_collection[0].name
    old["hyper3d_home_slot"] = list(old.location)
    kids = list(old.children_recursive)
    for o in kids:
        if o.name.startswith(name + "_"):
            o.name = orig_name + "_" + o.name[len(name) + 1:]
    old.name = orig_name
    coll = _coll(ORIG_COLL)
    for o in [old] + kids:
        G.link(o, coll)
    old.location = Vector(old["hyper3d_home_slot"]) + ORIG_LIFT
    return old


def restore_original(name):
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
    for o in kids:
        if o.name.startswith(orig.name + "_"):
            o.name = name + "_" + o.name[len(orig.name) + 1:]
    orig.name = name
    coll = bpy.data.collections[orig["hyper3d_home_coll"]]
    for o in [orig] + kids:
        G.link(o, coll)
    orig.location = Vector(orig["hyper3d_home_slot"])
    return orig


# ------------------------------------------------------------------------------------------------
# import / pieces
# ------------------------------------------------------------------------------------------------
def import_pieces(name):
    """BANG GLB -> {piece name: world-space Mesh copy} + the source material (shared atlas)."""
    sp = spec(name)
    src = os.path.join(G.PROJECT_DIR, sp["src"])
    if not os.path.exists(src):
        raise RuntimeError("BANG GLB missing: " + src)
    G.object_mode()
    before = set(bpy.data.objects)
    res = bpy.ops.import_scene.gltf(filepath=src)
    if 'FINISHED' not in res:
        raise RuntimeError("glTF import returned %r" % (res,))
    new = [o for o in bpy.data.objects if o not in before]
    pieces = {}
    mat = None
    for o in new:
        if o.type != 'MESH':
            continue
        me = o.data.copy()
        me.transform(o.matrix_world)
        me.name = "%s_h3d_piece_%s" % (name, o.name)
        pieces[o.name] = me
        if mat is None and len(me.materials):
            mat = me.materials[0]
    for o in new:
        d = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if d is not None and isinstance(d, bpy.types.Mesh) and d.users == 0:
            bpy.data.meshes.remove(d)
    for me in pieces.values():
        weld(me)
    return pieces, mat


def weld(me, dist=1e-5):
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=dist)
    bm.to_mesh(me)
    bm.free()
    me.update()


def _stats(me):
    import numpy as np
    co = _np(me)
    mn, mx = co.min(0), co.max(0)
    return {"min": mn, "max": mx, "c": co.mean(0), "ext": mx - mn, "vol": float(np.prod(np.maximum(mx - mn, 1e-4))),
            "n": len(co)}


def _transform_all(pieces, mtx):
    for me in pieces.values():
        me.transform(mtx)
        me.update()


def classify(name, pieces):
    """{part: [piece names]} by geometry (spec 'roles' wins). Orients the pieces to face +Y first."""
    import numpy as np
    sp = spec(name)
    kind = sp["kind"]
    for ax, deg in sp.get("rot", []):
        _transform_all(pieces, Matrix.Rotation(math.radians(deg), 4, ax))
    st = {k: _stats(me) for k, me in pieces.items()}
    allp = np.concatenate([_np(me) for me in pieces.values()])
    ext = allp.max(0) - allp.min(0)
    # long horizontal axis: land / fish along Y, birds (wings) along X
    if (kind != "bird" and ext[0] > ext[1]) or (kind == "bird" and ext[1] > ext[0]):
        _transform_all(pieces, Matrix.Rotation(math.radians(90.0), 4, 'Z'))
        st = {k: _stats(me) for k, me in pieces.items()}
    roles = dict(sp.get("roles", {}))
    names = list(pieces)
    if not roles:
        roles = _auto_roles(kind, st)
    # face +Y: head (fish: away from the tail) in front of the body
    body_c = np.mean([st[p]["c"] for p, r in roles.items() if r == "Body"], axis=0)
    if kind == "fish" and any(r == "Tail" for r in roles.values()):
        tail_c = np.mean([st[p]["c"] for p, r in roles.items() if r == "Tail"], axis=0)
        flip = tail_c[1] > body_c[1]
    elif kind == "fish":
        flip = False
    elif any(r == "Head" for r in roles.values()):
        head_c = np.mean([st[p]["c"] for p, r in roles.items() if r == "Head"], axis=0)
        flip = head_c[1] < body_c[1]
    else:
        flip = False
    if sp.get("flip") is not None:
        flip = bool(sp["flip"])
    if flip:
        _transform_all(pieces, Matrix.Rotation(math.radians(180.0), 4, 'Z'))
        st = {k: _stats(me) for k, me in pieces.items()}
    if not sp.get("roles"):
        roles = _auto_roles(kind, st)      # sides / front-rear after the turn
    out = {}
    for p in names:
        out.setdefault(roles[p], []).append(p)
    made = set(sp.get("mirror", {})) | {c["to"] for c in sp.get("split", [])}
    if sp.get("legs_below"):
        made |= {"Leg_FL", "Leg_FR", "Leg_RL", "Leg_RR"}
    missing = [r for r in PARTS[kind] if r not in out and r not in made]
    if missing:
        raise RuntimeError("%s: BANG pieces do not cover %s (roles %s) - add spec 'roles' / 'cuts'" % (name, missing, roles))
    return out


def _auto_roles(kind, st):
    import numpy as np
    names = list(st)
    roles = {}
    if kind == "land":
        body = max(names, key=lambda p: st[p]["vol"])
        rest = [p for p in names if p != body]
        rest.sort(key=lambda p: st[p]["c"][2])
        if len(rest) != 6:
            raise RuntimeError("land animal: expected 7 BANG pieces, got %d - add spec 'roles'" % len(names))
        legs, upper = rest[:4], rest[4:]
        head = max(upper, key=lambda p: st[p]["c"][2])
        tail = [p for p in upper if p != head][0]
        roles[body], roles[head], roles[tail] = "Body", "Head", "Tail"
        ys = sorted(legs, key=lambda p: st[p]["c"][1])
        for grp, fr in ((ys[2:], "F"), (ys[:2], "R")):
            for p in grp:
                roles[p] = "Leg_%s%s" % (fr, "L" if st[p]["c"][0] < 0 else "R")
    elif kind == "bird":
        if len(names) != 6:
            raise RuntimeError("bird: expected 6 BANG pieces, got %d - add spec 'roles'" % len(names))
        wings = sorted(names, key=lambda p: abs(st[p]["c"][0]) + st[p]["ext"][0], reverse=True)[:2]
        for p in wings:
            roles[p] = "Wing_L" if st[p]["c"][0] < 0 else "Wing_R"
        rest = [p for p in names if p not in wings]
        legs = min(rest, key=lambda p: st[p]["c"][2])
        roles[legs] = "Legs"
        rest.remove(legs)
        body = max(rest, key=lambda p: st[p]["vol"])
        roles[body] = "Body"
        rest.remove(body)
        # head is round (tall for its width), the tail is flat
        ratio = {p: st[p]["ext"][2] / max(st[p]["ext"][0], st[p]["ext"][1], 1e-6) for p in rest}
        head = max(rest, key=lambda p: ratio[p])
        roles[head] = "Head"
        roles[[p for p in rest if p != head][0]] = "Tail"
    else:
        if len(names) != 4:
            raise RuntimeError("fish: expected 4 BANG pieces, got %d - add spec 'roles'" % len(names))
        fins = sorted(names, key=lambda p: abs(st[p]["c"][0]), reverse=True)[:2]
        for p in fins:
            roles[p] = "Fin_L" if st[p]["c"][0] < 0 else "Fin_R"
        rest = [p for p in names if p not in fins]
        body = max(rest, key=lambda p: st[p]["vol"])
        roles[body] = "Body"
        roles[[p for p in rest if p != body][0]] = "Tail"
    return roles


def _join_meshes(name, part, mes):
    if len(mes) == 1:
        me = mes[0]
    else:
        bm = bmesh.new()
        for m in mes:
            bm.from_mesh(m)
        me = bpy.data.meshes.new("%s_h3d_%s" % (name, part))
        bm.to_mesh(me)
        bm.free()
        for m in mes:
            if m.users == 0:
                bpy.data.meshes.remove(m)
    me.name = "%s_h3d_%s" % (name, part)
    return me


# ------------------------------------------------------------------------------------------------
# geometry helpers
# ------------------------------------------------------------------------------------------------
def _decimate(me, target):
    """Collapse-decimate `me` to ~target triangles (repeated passes: one collapse pass stalls on small
    parts). Returns (old tris, mesh) - G.apply_modifiers swaps the datablock, use the returned mesh."""
    t0 = _tris(me)
    for _ in range(4):
        if _tris(me) <= target * 1.08:
            break
        n0 = _tris(me)
        me = _decimate_once(me, target)
        if _tris(me) >= n0 * 0.98:
            break                                   # collapse stalls (non-manifold caps)
    for ang in (6.0, 12.0, 20.0):
        if _tris(me) <= target * 1.08:
            break
        # flat parts (fins, tail fans): dissolve nearly planar faces, re-triangulate
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(ang), use_dissolve_boundaries=False,
                                 verts=bm.verts[:], edges=bm.edges[:])
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bm.to_mesh(me)
        bm.free()
        me.update()
    return t0, me


def _decimate_once(me, target):
    t0 = _tris(me)
    if t0 <= target:
        return me
    ob = bpy.data.objects.new("_h3d_dec", me)
    bpy.context.scene.collection.objects.link(ob)
    try:
        mod = ob.modifiers.new("Decimate", 'DECIMATE')
        mod.decimate_type = 'COLLAPSE'
        mod.ratio = max(target / float(t0), 0.0005)
        mod.use_collapse_triangulate = True
        G.apply_modifiers(ob)
        new_me = ob.data
        ob.data = bpy.data.meshes.new("_h3d_tmp")       # keep new_me alive after the object goes
    finally:
        tmp = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if tmp.users == 0:
            bpy.data.meshes.remove(tmp)
    new_me.validate()
    return new_me


def close_holes(me):
    """Fill every open boundary loop (BANG cut faces); new corners take the vertex's existing UV."""
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = bm.loops.layers.uv.active
    bnd = [e for e in bm.edges if e.is_boundary]
    n = 0
    if bnd:
        vuv = {}
        if uv is not None:
            for f in bm.faces:
                for lp in f.loops:
                    vuv.setdefault(lp.vert.index, lp[uv].uv.copy())
        res = bmesh.ops.holes_fill(bm, edges=bnd, sides=0)
        newf = res.get("faces", [])
        if not newf:
            # holes_fill gives up on loops that touch themselves: triangulate the boundary instead
            res = bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=bnd)
            newf = res.get("geom", [])
            newf = [f for f in newf if isinstance(f, bmesh.types.BMFace)]
        if newf:
            tri = bmesh.ops.triangulate(bm, faces=newf)
            newf = tri.get("faces", newf)
        n = len(newf)
        if uv is not None:
            bm.verts.index_update()
            for f in newf:
                for lp in f.loops:
                    if lp.vert.index in vuv:
                        lp[uv].uv = vuv[lp.vert.index]
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    me.update()
    return len(bnd), n


def split_plane(name, parts, cut):
    """Move the faces of parts[cut['from']] in front of a plane (in the y-z side plane, coordinates as
    fractions of that part's bbox: point = (y frac, z frac), normal = (ny, nz)) and above zmin (frac) into
    parts[cut['to']] (joined if it exists). Holes are closed later."""
    import numpy as np
    src = parts[cut["from"]]
    co = _np(src)
    mn, mx = co.min(0), co.max(0)
    ext = mx - mn
    pt = list(cut["point"])
    nr = list(cut["normal"])
    if len(pt) == 2:
        pt = [0.5] + pt
    if len(nr) == 2:
        nr = [0.0] + nr
    p0 = Vector([mn[a] + pt[a] * ext[a] for a in range(3)])
    nrm = Vector(nr)
    zmin = mn[2] + cut.get("zmin", -1.0) * ext[2]
    zmax = mn[2] + cut.get("zmax", 2.0) * ext[2]
    ymin = mn[1] + cut.get("ymin", -1.0) * ext[1]
    ymax = mn[1] + cut.get("ymax", 2.0) * ext[1]
    xmax = cut.get("xmax", 9.0) * 0.5 * ext[0]
    cx = (mn[0] + mx[0]) * 0.5

    def take(f):
        c = f.calc_center_median()
        return ((c - p0).dot(nrm) > 0.0 and zmin <= c.z <= zmax and ymin <= c.y <= ymax
                and abs(c.x - cx) <= xmax)
    piece = src.copy()
    for me, keep_taken in ((src, False), (piece, True)):
        bm = bmesh.new()
        bm.from_mesh(me)
        kill = [f for f in bm.faces if take(f) != keep_taken]
        bmesh.ops.delete(bm, geom=kill, context='FACES')
        loose = [v for v in bm.verts if not v.link_faces]
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
        bm.to_mesh(me)
        bm.free()
        me.update()
    n = len(piece.polygons)
    to = cut["to"]
    if to in parts:
        parts[to] = _join_meshes(name, to, [parts[to], piece])
    else:
        piece.name = "%s_h3d_%s" % (name, to)
        parts[to] = piece
    return n


# bird parts re-aimed about their joints: (part, target direction of its farthest point from the pivot)
BIRD_AIM = {"Wing_R": (1.0, 0.0, 0.09), "Wing_L": (-1.0, 0.0, 0.09), "Head": (0.0, 1.0, -0.18),
            "Tail": (0.0, -1.0, 0.06), "Legs": (0.0, -0.12, -1.0)}


def _rotate_about(me, pivot, q):
    me.transform(Matrix.Translation(pivot) @ q.to_matrix().to_4x4() @ Matrix.Translation(-pivot))
    me.update()


def straighten_bird(parts, pivots):
    """Rodin birds come in a 'seen from above' pose (wings swept forward, head down, tail up, legs back):
    every part is turned about its joint so its far end points along BIRD_AIM, the legs go under the body
    centre (feet below the centre of mass for the standing pose), then the bird is put back on its feet."""
    import numpy as np
    out = {}
    for r, tgt in BIRD_AIM.items():
        if r not in parts:
            continue
        co = _np(parts[r])
        pv = np.array(pivots[r])
        far = co[int(np.argmax(np.linalg.norm(co - pv, axis=1)))]
        d = Vector((far - pv).tolist())
        if d.length < 1e-6:
            continue
        q = d.normalized().rotation_difference(Vector(tgt).normalized())
        _rotate_about(parts[r], pivots[r], q)
        out[r] = round(math.degrees(q.angle), 1)
    # legs under the body centre, hip at the belly
    if "Legs" in parts:
        body = _np(parts["Body"])
        cy = float((body[:, 1].min() + body[:, 1].max()) * 0.5)
        L = float(np.ptp(body[:, 1]))
        sel = (np.abs(body[:, 1] - cy) < 0.12 * L) & (np.abs(body[:, 0]) < 0.12 * L)
        belly = float(body[sel, 2].min()) if sel.any() else float(body[:, 2].min())
        new = Vector((0.0, cy, belly + 0.03 * L))
        parts["Legs"].transform(Matrix.Translation(new - pivots["Legs"]))
        parts["Legs"].update()
        pivots["Legs"] = new
    # back on the feet
    lo = min(float(_np(m)[:, 2].min()) for m in parts.values())
    for r in parts:
        parts[r].transform(Matrix.Translation((0.0, 0.0, -lo)))
        parts[r].update()
        pivots[r] = pivots[r] + Vector((0.0, 0.0, -lo))
    return out


def split_legs(name, parts, spec_):
    """Faces of the Body below z frac -> Leg_FL / FR / RL / RR by quadrant (front = y above y_mid frac,
    left = x < 0). For bodies whose legs BANG did not separate."""
    src = parts["Body"]
    co = _np(src)
    mn, mx = co.min(0), co.max(0)
    ext = mx - mn
    zc = mn[2] + spec_["z"] * ext[2]
    ym = mn[1] + spec_.get("y_mid", 0.5) * ext[1]
    groups = {"Leg_FL": set(), "Leg_FR": set(), "Leg_RL": set(), "Leg_RR": set()}
    bm = bmesh.new()
    bm.from_mesh(src)
    bm.faces.ensure_lookup_table()
    for f in bm.faces:
        c = f.calc_center_median()
        if c.z < zc:
            groups["Leg_%s%s" % ("F" if c.y > ym else "R", "L" if c.x < 0.0 else "R")].add(f.index)
    bm.free()
    counts = {}
    for leg, keep in groups.items():
        me = src.copy()
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in keep], context='FACES')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bm.to_mesh(me)
        bm.free()
        me.name = "%s_h3d_%s" % (name, leg)
        if leg in parts:
            parts[leg] = _join_meshes(name, leg, [parts[leg], me])
        else:
            parts[leg] = me
        counts[leg] = len(keep)
    allk = set().union(*groups.values())
    bm = bmesh.new()
    bm.from_mesh(src)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index in allk], context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.to_mesh(src)
    bm.free()
    src.update()
    return counts


def carve(me, lo, hi):
    """Delete the faces whose centre lies inside the box lo..hi (glued pieces)."""
    bm = bmesh.new()
    bm.from_mesh(me)
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        if lo[0] <= c.x <= hi[0] and lo[1] <= c.y <= hi[1] and lo[2] <= c.z <= hi[2]:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.to_mesh(me)
    bm.free()
    me.update()
    return len(kill)


def _boundary_count(me):
    bm = bmesh.new()
    bm.from_mesh(me)
    n = sum(1 for e in bm.edges if e.is_boundary)
    bm.free()
    return n


def contact_pivot(part_me, body_me, eps):
    """Centroid of the part's vertices within `eps` of the body surface (+ their spread)."""
    import numpy as np
    from mathutils.bvhtree import BVHTree
    bm = bmesh.new()
    bm.from_mesh(body_me)
    bvh = BVHTree.FromBMesh(bm)
    bm.free()
    co = _np(part_me)
    if len(co) > 20000:
        co = co[::len(co) // 20000 + 1]
    d = np.empty(len(co))
    for i, p in enumerate(co):
        hit = bvh.find_nearest(Vector(p))
        d[i] = hit[3] if hit[0] is not None else 1e9
    for k in (1.0, 2.0, 4.0, 8.0):
        sel = d < eps * k
        if sel.sum() >= 6:
            break
    if sel.sum() < 3:
        sel = d <= np.partition(d, min(8, len(d) - 1))[min(8, len(d) - 1)]
    pts = co[sel]
    c = pts.mean(0)
    spread = float(np.median(np.linalg.norm(pts - c, axis=1)))
    return Vector(c.tolist()), spread, int(sel.sum())


def _uv_lookup(meshes):
    """KD-tree over loop positions of `meshes` -> UV of the nearest loop."""
    pts, uvs = [], []
    for me in meshes:
        uvl = me.uv_layers.active
        if uvl is None:
            continue
        for lp in me.loops:
            pts.append(me.vertices[lp.vertex_index].co.copy())
            uvs.append(uvl.data[lp.index].uv.copy())
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    return kd, uvs


def add_ball(me, centre, radius, kd_uv, subdiv=1):
    """Low-poly sphere (ball joint) at `centre`, UVs from the nearest surface loop; joined into `me`."""
    kd, uvs = kd_uv
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")
    ret = bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=radius, matrix=Matrix.Translation(centre))
    vset = set(ret["verts"])
    faces = {f for v in vset for f in v.link_faces}
    for f in faces:
        for lp in f.loops:
            _, i, _ = kd.find(lp.vert.co)
            lp[uv].uv = uvs[i]
        if me.materials:
            f.material_index = 0
    bm.to_mesh(me)
    bm.free()
    me.update()
    return len(faces)


# ------------------------------------------------------------------------------------------------
# material
# ------------------------------------------------------------------------------------------------
def _make_material(name, sp, src):
    for m in list(bpy.data.materials):
        if m.name == sp["material"] and m.users == 0:
            bpy.data.materials.remove(m)
    mat = src.copy()
    mat.name = sp["material"]
    for img in {n.image for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None}:
        base = img.name.split(".")[0]
        role = _IMG_ROLES.get(base)
        if role:
            target = "T_%s_Rodin_%s" % (_camel(name), role)
            stale = bpy.data.images.get(target)
            if stale is not None and stale is not img and stale.users == 0:
                bpy.data.images.remove(stale)
            img.name = target
        w, h = img.size
        if max(w, h) > sp["tex"]:
            img.scale(sp["tex"], sp["tex"])
        img.pack()
    return mat


# ------------------------------------------------------------------------------------------------
# build
# ------------------------------------------------------------------------------------------------
def _withers(parts):
    """Height of the back above the front legs (land) = shoulder height."""
    import numpy as np
    body = _np(parts["Body"])
    fy = np.mean([_np(parts[p])[:, 1].mean() for p in ("Leg_FL", "Leg_FR")])
    length = body[:, 1].max() - body[:, 1].min()
    sel = np.abs(body[:, 1] - fy) < 0.10 * length
    return float(body[sel, 2].max()) if sel.any() else float(body[:, 2].max())


def build(name):
    import numpy as np
    sp = spec(name)
    kind = sp["kind"]
    old = old_entry(name)
    G.object_mode()
    keep_original(name)
    if bpy.data.objects.get(name) is not None:
        if bpy.data.objects[name].get("gta_author") != AUTHOR:
            raise RuntimeError("name collision: %r exists and is not a hyper3d animal" % name)
        G.delete_hierarchy(name)
    pieces, src_mat = import_pieces(name)
    log = ["%s: %d BANG pieces %s" % (name, len(pieces), {k: _tris(m) for k, m in pieces.items()})]
    groups = classify(name, pieces)
    parts = {r: _join_meshes(name, r, [pieces[p] for p in ps]) for r, ps in groups.items()}
    log.append("   roles %s" % {r: ps for r, ps in groups.items()})
    # manual fix-ups: a part missing / glued into the body -> mirror image of its partner, the glued
    # copy carved out of the Body (the hole is closed later)
    for dst, src_part in sp.get("mirror", {}).items():
        me = parts[src_part].copy()
        me.transform(Matrix.Scale(-1.0, 4, (1.0, 0.0, 0.0)))
        me.flip_normals()
        me.name = "%s_h3d_%s" % (name, dst)
        co = _np(me)
        mn, mx = co.min(0), co.max(0)
        pad = 0.12 * (mx - mn)
        top = mx[2] - 0.04 * (mx[2] - mn[2])
        n = carve(parts["Body"], (mn[0] - pad[0], mn[1] - pad[1], mn[2] - 0.05), (mx[0] + pad[0], mx[1] + pad[1], top))
        if dst in parts:
            bpy.data.meshes.remove(parts[dst])
        parts[dst] = me
        log.append("   MANUAL %s = mirror of %s, %d glued Body faces carved out" % (dst, src_part, n))
    for cut in sp.get("split", []):
        n = split_plane(name, parts, cut)
        log.append("   MANUAL %s cut out of %s by a plane (%d faces)" % (cut["to"], cut["from"], n))
    if sp.get("legs_below"):
        n = split_legs(name, parts, sp["legs_below"])
        log.append("   MANUAL 4 legs = Body below %.2f of its height, by quadrant %s" % (sp["legs_below"]["z"], n))
    # ---- scale + placement
    allp = np.concatenate([_np(m) for m in parts.values()])
    if kind == "land":
        ground = allp[:, 2].min()
        _transform_all(parts, Matrix.Translation((0.0, 0.0, -ground)))
        s = float(old["shoulder_height"]) / _withers(parts)
        what = "withers %.3f -> %.3f" % (_withers(parts), old["shoulder_height"])
    elif kind == "bird":
        s = float(old.get("wing_span", old["size"][0])) / float(allp[:, 0].max() - allp[:, 0].min())
        what = "wing span -> %.3f" % float(old.get("wing_span", old["size"][0]))
    else:
        s = float(old["length"]) / float(allp[:, 1].max() - allp[:, 1].min())
        what = "length -> %.3f" % float(old["length"])
    _transform_all(parts, Matrix.Scale(s, 4))
    allp = np.concatenate([_np(m) for m in parts.values()])
    body = _np(parts["Body"])
    off = Vector((-(body[:, 0].max() + body[:, 0].min()) * 0.5, -(allp[:, 1].max() + allp[:, 1].min()) * 0.5, 0.0))
    if kind == "fish":
        off.z = -(allp[:, 2].max() + allp[:, 2].min()) * 0.5
    else:
        off.z = -allp[:, 2].min()
    _transform_all(parts, Matrix.Translation(off))
    log.append("   scale %.4f (%s)" % (s, what))
    # ---- pivots (contact with the Body, before decimation = precise)
    length = float(np.ptp(np.concatenate([_np(m) for m in parts.values()])[:, 1]))
    eps = 0.012 * length
    pivots, radii = {}, {}
    bstat = _stats(parts["Body"])
    pivots["Body"] = Vector(((bstat["min"] + bstat["max"]) * 0.5).tolist())
    for r, me in parts.items():
        if r == "Body":
            continue
        c, spread, n = contact_pivot(me, parts["Body"], eps)
        pivots[r] = c
        radii[r] = spread
    # land legs: pivot at the top of the leg (shoulder / hip), x / y from the contact zone
    for r in [p for p in parts if p.startswith("Leg_")]:
        co = _np(parts[r])
        pivots[r] = Vector((pivots[r].x, pivots[r].y, max(pivots[r].z, float(np.percentile(co[:, 2], 92)))))
        top = co[co[:, 2] > np.percentile(co[:, 2], 80)]
        radii[r] = 0.5 * float(min(np.ptp(top[:, 0]), np.ptp(top[:, 1])))
    # left / right pairs mirrored exactly
    for a, b in (("Leg_FL", "Leg_FR"), ("Leg_RL", "Leg_RR"), ("Wing_L", "Wing_R"), ("Fin_L", "Fin_R")):
        if a in pivots and b in pivots:
            x = (abs(pivots[a].x) + abs(pivots[b].x)) * 0.5
            y = (pivots[a].y + pivots[b].y) * 0.5
            z = (pivots[a].z + pivots[b].z) * 0.5
            pivots[a], pivots[b] = Vector((-x, y, z)), Vector((x, y, z))
            rr = (radii[a] + radii[b]) * 0.5
            radii[a] = radii[b] = rr
    for r in ("Head", "Tail", "Legs"):
        if r in pivots:
            pivots[r].x = 0.0
    if kind == "bird":
        log.append("   bird pose %s" % straighten_bird(parts, pivots))
        # the straightened wings are longer than the swept ones: scale to the old span again (about the
        # origin = feet on the ground, centre line)
        allp = np.concatenate([_np(m) for m in parts.values()])
        want = float(old.get("wing_span", old["size"][0]))
        s2 = want / float(np.ptp(allp[:, 0]))
        for r in parts:
            parts[r].transform(Matrix.Scale(s2, 4))
            parts[r].update()
            pivots[r] = pivots[r] * s2
        radii = {r: v * s2 for r, v in radii.items()}
        length = length * s2
        log.append("   span rescale %.4f -> %.3f" % (s2, want))
    # ---- decimate, close holes, shade
    budget = sp["budget"]
    tri_log = {}
    for r in list(parts):
        nb, nf = close_holes(parts[r]) if sp.get("close_holes", True) else (0, 0)   # caps first
        if sp.get("uv_free_decimate"):
            kd_uv0 = _uv_lookup([parts[r]])
            while parts[r].uv_layers:
                parts[r].uv_layers.remove(parts[r].uv_layers[0])
        t0, me = _decimate(parts[r], max(int(budget * SHARE[kind][r]), 24))
        if sp.get("uv_free_decimate"):
            # UVs back from the nearest original surface point (tiny parts: one colour per corner)
            uvl = me.uv_layers.new(name="UVMap")
            kd, uvs = kd_uv0
            for lp in me.loops:
                _, i, _ = kd.find(me.vertices[lp.vertex_index].co)
                uvl.data[lp.index].uv = uvs[i]
        parts[r] = me
        nb2, nf2 = close_holes(me) if sp.get("close_holes", True) else (0, 0)
        tri_log[r] = "%d->%d%s%s" % (t0, _tris(me), (" holes %d edges/%d faces" % (nb, nf)) if nb else "",
                                     (" +%d after decimation" % nf2) if nb2 else "")
    log.append("   tris %s" % tri_log)
    # ---- ball joints
    if sp["balls"]:
        kd_uv = _uv_lookup(list(parts.values()))
        for r, me in parts.items():
            if r == "Body":
                continue
            rad = max(min(radii[r] * 0.95, 0.09 * length), 0.004 * length)
            add_ball(me, pivots[r], rad, kd_uv, subdiv=1 if kind != "fish" or name == "shark" else 0)
    # ---- objects
    root = G.asset_root(name, COLL, G.slot("animals", sp["slot"]), rebuild=False)
    root["gta_author"] = AUTHOR
    root["hyper3d_generation"] = sp["generation_id"]
    root["hyper3d_bang"] = sp.get("bang_id", "")
    root["hyper3d_source"] = sp["src"].replace("\\", "/")
    mat = _make_material(name, sp, src_mat)
    coll = root.users_collection[0]
    for r in PARTS[kind]:
        me = parts[r]
        me.transform(Matrix.Translation(-pivots[r]))
        me.materials.clear()
        me.materials.append(mat)
        for poly in me.polygons:
            poly.material_index = 0
        ob = bpy.data.objects.new(name + SEP + r, me)
        coll.objects.link(ob)
        ob.parent = root
        ob.location = pivots[r]
        G.shade_smooth(ob, SMOOTH_ANGLE)
    bpy.context.view_layer.update()
    total = sum(_tris(parts[r]) for r in PARTS[kind])
    log.append("BUILT %s: %d tris, pivots %s" % (name, total, {r: tuple(round(v, 3) for v in pivots[r]) for r in PARTS[kind]}))
    print("\n".join(log))
    return root


# ------------------------------------------------------------------------------------------------
# export / manifest
# ------------------------------------------------------------------------------------------------
def export(name):
    import hyper3d_characters as HP
    root = bpy.data.objects.get(name)
    if root is None or root.get("gta_author") != AUTHOR:
        raise RuntimeError("%r is not a hyper3d animal" % name)
    G.validate(name)
    path = G.export_glb(name, "animals/%s.glb" % name)
    js = HP._strip_prefix(path, name + SEP)
    print("EXPORTED %s (%d bytes): nodes %s, materials %s, images %s" % (path, os.path.getsize(path),
          [n.get("name") for n in js.get("nodes", [])], [m.get("name") for m in js.get("materials", [])],
          [i.get("name") for i in js.get("images", [])]))
    return path


def _part(name, r):
    return bpy.data.objects.get(name + SEP + r)


def graze_pitch(name):
    """Head pitch (Godot X, degrees, negative = down) that brings the muzzle to ~2 % of the shoulder height."""
    import numpy as np
    head = _part(name, "Head")
    if head is None:
        return -65.0
    co = _np(head.data)
    base = np.array(head.location)
    sh = float(old_entry(name).get("shoulder_height", 0.5))
    best = float(old_entry(name).get("graze_head_pitch_deg", -65.0))   # short neck: keep the old pose
    for deg in range(-20, -86, -1):
        a = math.radians(deg)
        c, s = math.cos(a), math.sin(a)
        # Blender rotation about X by the same angle as Godot's
        z = co[:, 1] * s + co[:, 2] * c + base[2]
        if z.min() <= 0.02 * sh + 0.01:
            best = float(deg)
            break
    return best


def entry(name):
    import numpy as np
    sp = spec(name)
    old = old_entry(name)
    v = G.validate(name)
    mn, mx = v['min'], v['max']
    kind = sp["kind"]
    pivots = {}
    for r in PARTS[kind]:
        pivots[r] = _g(_part(name, r).location)
    e = {"id": name, "file": name + ".glb", "kind": kind,
         "size": [round(mx[0] - mn[0], 3), round(mx[2] - mn[2], 3), round(mx[1] - mn[1], 3)],
         "parts": list(PARTS[kind]), "length": round(mx[1] - mn[1], 3), "pivots": pivots, "tris": v['tris'],
         "tags": list(old.get("tags", [])), "materials": [sp["material"]],
         "source": "hyper3d_rodin", "hyper3d": {"generation": sp["generation_id"], "bang": sp.get("bang_id", ""),
                                               "prompt": sp["source"]}}
    for k in ("walk_speed", "run_speed"):
        if k in old:
            e[k] = old[k]
    if kind == "land":
        parts = {r: _part(name, r) for r in PARTS[kind]}
        world = {}
        for r, ob in parts.items():
            me = ob.data.copy()
            me.transform(Matrix.Translation(ob.location))
            world[r] = me
        e["shoulder_height"] = round(_withers(world), 3)
        for me in world.values():
            bpy.data.meshes.remove(me)
        e["leg_length"] = round(pivots["Leg_FL"][1], 3)
        e["graze_head_pitch_deg"] = graze_pitch(name)
        e["body_radius"] = round(max(mx[0] - mn[0], 0.5 * (mx[1] - mn[1])) * 0.5, 3)
    elif kind == "bird":
        body = _part(name, "Body")
        bz = _np(body.data)[:, 2] + body.location.z
        e["shoulder_height"] = round(float(bz.max()), 3)
        e["body_radius"] = round((mx[1] - mn[1]) * 0.5, 3)
        e["wing_span"] = round(mx[0] - mn[0], 3)
        e["poses"] = bird_poses(name)
        e["flap_axis"] = "z"
    else:
        e["shoulder_height"] = 0.0
        e["body_radius"] = round(max(mx[0] - mn[0], 0.5 * (mx[1] - mn[1])) * 0.5, 3)
    return e


def bird_poses(name):
    """Folded (standing) wing pose for the straightened Rodin wings (span along +-X, broad face up): the span
    turned to point back along the body, 12 deg down, leading edge up, broad face against the flank; Godot
    euler YXZ (102, 0, +-90) = basis columns X -> (0, -sin12, cos12), Y -> (-1, 0, 0) (right wing).
    Span shrunk to 60 % (the wing tucks under the tail)."""
    return {"folded": {"Wing_R": {"rotation_degrees": [102.0, 0.0, 90.0], "scale": [0.6, 1.0, 1.0]},
                       "Wing_L": {"rotation_degrees": [102.0, 0.0, -90.0], "scale": [0.6, 1.0, 1.0]}},
            "flight": {"Legs": {"rotation_degrees": [-80.0, 0.0, 0.0]}}}


def write_manifest(ids=None):
    """Replace the entries of the built Rodin animals in manifest_animals.json (others kept)."""
    with open(MANIFEST, encoding="utf-8") as f:
        data = json.load(f)
    ids = ids or [a for a in ORDER if bpy.data.objects.get(a) is not None and bpy.data.objects[a].get("gta_author") == AUTHOR]
    new = {a: entry(a) for a in ids}
    data["animals"] = [new.get(e["id"], e) for e in data["animals"]]
    data["_comment"] = ("Rodin animals (hyper3d_animals.py, branch hyper3d-models) and procedural ones (nature_animals.py). "
                        "Rigid part nodes with origins at the joints, facing -Z in Godot. 'pivots' = rest position of "
                        "every part node in Godot axes.")
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    print("MANIFEST %s: %s" % (MANIFEST, list(new)))
    return new


def compare(name):
    old = old_entry(name)
    new = entry(name)
    rows = []
    for k in ("size", "shoulder_height", "length", "leg_length", "wing_span", "tris", "graze_head_pitch_deg", "body_radius"):
        if k in old or k in new:
            rows.append("%-20s old %-24s new %s" % (k, old.get(k), new.get(k)))
    print("COMPARE %s\n   " % name + "\n   ".join(rows))
    return new


# ------------------------------------------------------------------------------------------------
# previews
# ------------------------------------------------------------------------------------------------
def preview(name, exploded=1.0, out=None, views=("side", "three_quarter"), res=420):
    """Side / 3-4 preview; exploded > 1 pushes every part away from the Body by that factor."""
    import hyper3d_cars as HC
    root = bpy.data.objects[name]
    body = _part(name, "Body")
    saved = {}
    if exploded != 1.0:
        for ob in root.children:
            if ob is body:
                continue
            saved[ob] = ob.location.copy()
            d = ob.location - body.location
            ob.location = body.location + d * exploded
        bpy.context.view_layer.update()
    try:
        HC.preview(name, out or ("hyper3d_animal_%s%s" % (name, "_exploded" if exploded != 1.0 else "")), views=views, res=res)
    finally:
        for ob, loc in saved.items():
            ob.location = loc
        bpy.context.view_layer.update()


def drop_raw(name):
    for o in [o for o in bpy.data.objects if o.name.startswith(name + "_h3d_piece")]:
        bpy.data.objects.remove(o, do_unlink=True)
    for me in [m for m in bpy.data.meshes if m.name.startswith(name + "_h3d_piece") and m.users == 0]:
        bpy.data.meshes.remove(me)


DEBUG_COLORS = [("red", (0.9, 0.1, 0.1)), ("green", (0.1, 0.8, 0.1)), ("blue", (0.15, 0.3, 0.95)), ("yellow", (0.95, 0.85, 0.1)),
                ("magenta", (0.85, 0.1, 0.8)), ("cyan", (0.1, 0.85, 0.85)), ("orange", (1.0, 0.5, 0.05)), ("white", (0.95, 0.95, 0.95)),
                ("black", (0.05, 0.05, 0.05)), ("brown", (0.45, 0.25, 0.1))]


def debug_pieces(name, views=("side", "front", "top"), rot=None, res=420):
    """Raw BANG pieces, one flat colour each, rendered under a temp root 'dbg_<name>' (legend printed).
    `rot` = optional [(axis, degrees)] applied first (to see the oriented model)."""
    import hyper3d_cars as HC
    pieces, _ = import_pieces(name)
    if rot:
        for ax, deg in rot:
            _transform_all(pieces, Matrix.Rotation(math.radians(deg), 4, ax))
    G.delete_hierarchy("dbg_" + name)
    root = G.asset_root("dbg_" + name, "HYPER3D_DEBUG", (0.0, -60.0, 0.0), rebuild=True)
    legend = []
    for i, (k, me) in enumerate(sorted(pieces.items())):
        cname, rgb = DEBUG_COLORS[i % len(DEBUG_COLORS)]
        mat = bpy.data.materials.get("_dbg_" + cname) or bpy.data.materials.new("_dbg_" + cname)
        mat.diffuse_color = (rgb[0], rgb[1], rgb[2], 1.0)
        me.materials.clear()
        me.materials.append(mat)
        ob = bpy.data.objects.new("dbg_%s_%s" % (name, k), me)
        root.users_collection[0].objects.link(ob)
        ob.parent = root
        st = _stats(me)
        legend.append("%s=%s c%s ext%s" % (k, cname, st["c"].round(2).tolist(), st["ext"].round(2).tolist()))
    HC.preview("dbg_" + name, "hyper3d_animal_%s_pieces" % name, views=views, res=res, color_type='MATERIAL')
    G.delete_hierarchy("dbg_" + name)
    print("PIECES %s: %s" % (name, "; ".join(legend)))
