"""hyper3d_weapons.py - Hyper3D Rodin weapon models for Halcyon Bay (EXPERIMENT, branch hyper3d-models).

NOT part of the Fable 5.2 benchmark build: the benchmark prompt (section 2) forbids external 3D
generation. This module swaps chosen weapon models for Hyper3D Rodin Gen-2.5 generations and fits
them to the weapon contract (docs/ARCHITECTURE.md 8.3, docs/WEAPON_ASSETS.md).

Run inside ONE execute_blender_code call (atomic, never relies on selection):

    import sys, importlib
    P = r"G:\\YouTube\\Fable 5.2 Effort Test GTA\\Ultracode\\tools\\blender"
    for p in (P, P + r"\\assets"):
        if p not in sys.path: sys.path.append(p)
    import gta_bl as G; importlib.reload(G)
    import weapons as W; importlib.reload(W)
    import hyper3d_weapons as H; importlib.reload(H)
    G.assert_master()
    H.build("pistol"); H.export("pistol"); H.update_manifest("pistol"); H.drop_raw("pistol"); G.save()
    # back to the procedural model:
    # H.restore_original("pistol"); W.export("pistol"); W.write_manifests(); G.save()

What build(<id>) does:
1. imports the raw Rodin GLB (spec(id)["src"], downloaded from Hyper3D) into the collection
   HYPER3D_RAW as '<id>_rodin_raw' (re-imported whenever it is missing),
2. keeps the procedural model for comparison: root '<id>' -> '<id>_lowpoly_orig' in the collection
   HYPER3D_ORIGINALS (also saved as GLB in qa/original_models/weapons/),
3. creates the new root '<id>' at the weapon's slot (custom property gta_author = 'hyper3d', so
   weapons.build('<id>') refuses to overwrite it). 'Body' = the Rodin mesh rotated so the barrel
   points +Y, scaled to its real length, origin on the right-hand grip, decimated to a game budget
   (the Rodin PBR textures keep the detail), the dense mesh's smooth normals transferred back as
   custom normals, material spec(id)["material"] (default M_<Id>_Rodin)
   (Rodin base colour / normal / metal-rough textures, not the tintable M_Weapon_Finish),
4. adds the markers measured on the Rodin mesh (positions relative to the grip origin) and copies
   the attachments of the procedural model whose shape fits, moved onto the new mounting points.
   Parts that are not carried over are listed by skipped(id) (written to the manifest entry).
"""
import bpy
import bmesh
import math
import os
import json
import importlib
from mathutils import Vector, Matrix

import gta_bl as G
import weapons as W

AUTHOR = "hyper3d"
RAW_COLL = "HYPER3D_RAW"
ORIG_COLL = "HYPER3D_ORIGINALS"
RAW_PARK = Vector((0.0, 0.0, 300.0))          # raw imports are parked far above the island
ORIG_LIFT = Vector((0.0, 0.0, 0.4))           # the kept procedural model floats above its slot

# Positions: Blender axes of the fitted weapon (x right, y barrel, z up), metres.
# 'rot'  = rotations [(axis, degrees), ...] applied in order to the raw mesh (after the optional
#          'pca' alignment: longest axis -> Y, thinnest -> X, a proper rotation, never a mirror).
# 'grip' = where the origin goes, measured on the rotated + scaled Rodin mesh:
#          x absolute, y from the rear face, z from the bottom face.
# 'markers' = relative to that origin. 'attachments' = (dx, dy, dz) added to the old placement.
# Since 2026-11-17 the Hyper3D weapons get NO attachments / separate Mag (user decision); the pistol,
# the first one, keeps the three it already had. Parts of the old model that are not carried over are
# listed automatically (see skipped()); 'skipped_notes' overrides the reason per part.
RODIN = "rodin_generate Gen-2.5-High, texture_delight, refs Guns/%s main + opposite"
SPECS = {
    "pistol": {
        "generation_id": "9538907d-7d05-43fc-86d4-b9ce2c3a6ce2",
        "rot": [("Z", 180.0)],            # imported Rodin mesh: barrel along -Y, up +Z
        "length": 0.204,                  # full-size polymer pistol: 204 x 138 x 34 mm
        "grip": (0.0, 0.049, 0.0677),     # grip centre at 49 % of the height (same as the old model)
        "target_tris": 40000,             # 20k showed wavy shading on the flat slide; Godot builds LODs
        "markers": {
            "Muzzle": (0.0, 0.155, 0.0542),             # bore axis (z 0.1219 from bottom) at the muzzle face
            "Muzzle_Suppressed": (0.0, 0.280, 0.0542),  # Muzzle + suppressor length 0.125 (old model)
            "Eject": (0.014, 0.052, 0.0583),            # right side, centre of the ejection port
            "Grip_L": (-0.0038, 0.0242, -0.0218),       # old marker scaled by the size ratio
            "Flashlight": (0.0, 0.159, 0.0128),         # lens centre of the moved Att_Flashlight
        },
        "attachments": {
            "Att_Suppressor": (0.0, 0.0175, -0.0098),   # onto the new bore axis / muzzle face
            "Att_Scope": (0.0, 0.003, -0.0184),         # onto the slide top, just ahead of the rear sight
            "Att_Flashlight": (0.0, 0.0175, -0.0077),   # under the accessory rail, ahead of the trigger guard
        },
        "skipped_notes": {
            "Mag": "procedural magazine is 34 x 72 mm, the Rodin grip only ~31 x 59 mm: it would stick "
                   "out of the grip; the Rodin body already contains the magazine",
            "Att_ExtMag": "same footprint as the old Mag (34 x 72 mm): sticks out of the slimmer Rodin grip",
        },
    },
}

# The 2026-11-17 batch (rodin_generate started 13:35:37 for all seven). Lengths = the procedural models'
# (game-tuned real sizes); grips / markers measured on the Rodin meshes with sample_points().
SPECS.update({
    "assault_rifle": {
        "generation_id": "2365f583-c401-4aa6-a474-ee85b0222882",
        "rot": [("Z", 180.0)],            # raw: muzzle -Y, up +Z
        "length": 0.93,
        "grip": (-0.0024, 0.283, 0.150),  # pistol-grip centre at z 0.15 (below the trigger guard), x = bore
        "markers": {
            "Muzzle": (0.0, 0.647, 0.120),      # bore axis (z 0.270) at the flash-hider face (y 0.93)
            "Eject": (0.0384, 0.127, 0.095),    # right side, ejection port (y 0.41; right wall +8 mm vs left)
            "Grip_L": (0.0, 0.300, 0.078),      # old offset: 30 cm ahead, just under the handguard (z 0.23)
        },
    },
    "sniper_rifle": {
        "generation_id": "a000b55a-20cc-4738-b495-5a00d03e7ee1",
        "rot": [("Z", 180.0)],
        "length": 1.25,
        "grip": (-0.018, 0.333, 0.100),   # grip column between thumbhole (ends y 0.306) and trigger guard
        "markers": {                       # (x = bore axis, which sits 8 mm left of the stock centre)
            "Muzzle": (0.0, 0.917, 0.107),      # bore axis (z 0.207) at the muzzle-brake face (y 1.25)
            "Eject": (0.041, 0.147, 0.100),     # right receiver wall (x +0.023) ahead of the bolt handle
            "Grip_L": (0.0, 0.300, 0.025),      # old offset: 30 cm ahead, under the fore-end (z 0.129)
        },
    },
    "pump_shotgun": {
        "generation_id": "4f3e5f0f-fa2e-411e-94e5-30911963ae3d",
        "rot": [("Z", 180.0)],
        "length": 1.02,
        "grip": (0.0, 0.271, 0.127),      # centre of the stock wrist (measured across the slanted wrist)
        "markers": {
            "Muzzle": (0.0, 0.749, 0.0556),     # bore axis (z 0.183) at the barrel face (y 1.02)
            "Eject": (0.022, 0.189, 0.048),     # right receiver wall, front half (port), y 0.46
            "Grip_L": (0.0, 0.410, -0.019),     # old offset: 41 cm ahead, under the pump fore-end (z 0.112)
        },
    },
    "smg": {
        "generation_id": "633eb66b-bb48-4d9c-b1fc-62e5cf2d0beb",
        "rot": [("Z", 180.0)],
        "length": 0.61,                   # folding stock extended
        "grip": (0.0009, 0.229, 0.140),   # pistol-grip centre at z 0.14 (trigger guard bottom is 0.147)
        "markers": {
            "Muzzle": (0.0, 0.381, 0.097),      # bore axis (z 0.237) at the flash-hider face (y 0.61)
            "Eject": (0.022, 0.141, 0.105),     # right receiver wall, ejection-port frame (y 0.37)
            "Grip_L": (0.0, 0.270, 0.010),      # on the built-in vertical fore-grip (y 0.48-0.52); the old
        },                                      # model held the magazine because its fore-grip was Att_Grip
    },
    "rocket_launcher": {
        "generation_id": "a9cfbf85-0049-456e-a4b5-c2594d6acdd6",
        "rot": [("Z", 180.0)],
        "length": 1.26,                   # including the warhead (part of the Rodin body)
        "grip": (0.0005, 0.700, 0.100),   # slanted pistol grip (behind the trigger) at z 0.10
        "markers": {
            "Muzzle": (0.0, 0.375, 0.152),      # tube axis (z 0.252) at the front bell face (y 1.075);
                                                # the warhead sticks out beyond it, as on the old model
            "Eject": (0.0, -0.700, 0.149),      # back-blast point: tube axis at the rear venturi face (y 0)
            "Grip_L": (0.0, 0.222, 0.088),      # old offset: 22 cm ahead, under the tube (z 0.193)
        },
        "skipped_notes": {"Mag": "the warhead is part of the Rodin body (no separate mesh): it stays visible "
                                 "after firing (spec hide_mag_when_empty has nothing to hide)"},
    },
    "knife": {
        "generation_id": "aecaaa8e-0965-46e0-aeeb-42a675340a2e",
        "rot": [("X", 90.0)],             # raw: tip -Z, spine +Y -> tip +Y, spine up, edge down (old knife)
        "length": 0.32,
        "grip": (0.0, 0.072, 0.042),      # middle of the handle (pommel 0-0.007, guard at 0.135)
        "markers": {                       # melee: as the old knife - no Eject
            "Muzzle": (0.0, 0.248, 0.0117),     # blade tip (y 0.32, z 0.054)
            "Grip_L": (0.0, -0.030, 0.0),       # old marker: 3 cm behind the right hand
        },
    },
    "bat": {
        "generation_id": "c341d33f-8414-4f54-b141-08881801b26d",
        "rot": [("Z", 90.0)],             # raw: barrel +X, knob -X -> barrel +Y (old bat: head forward)
        "length": 0.83,
        "grip": (0.0, 0.140, 0.0365),     # on the taped handle, 14 cm from the knob end (old bat)
        "markers": {                       # melee: as the old bat - no Eject
            "Muzzle": (0.0, 0.690, 0.0),        # head: far end of the barrel on the axis (y 0.83)
            "Grip_L": (0.0, -0.085, 0.0),       # old marker: 8.5 cm behind the right hand
        },
    },
})

# Old weapons without a Rodin reference get the nearest Rodin weapon (user decision 2026-11-17 evening: no
# procedural weapon models left). The donor mesh is scaled to the old weapon's length; grip and markers
# are the donor's, scaled by the same factor; no attachments (as all Hyper3D weapons).
VARIANTS = {
    "heavy_pistol": {"donor": "pistol", "length": 0.284},
    "carbine": {"donor": "assault_rifle", "length": 0.821},
    "auto_shotgun": {"donor": "pump_shotgun", "length": 1.053},
    "marksman_rifle": {"donor": "sniper_rifle", "length": 1.122},
    # the rocket launcher at 0.57 matches the old launcher's 0.115 x 0.258 m section almost exactly
    "grenade_launcher": {"donor": "rocket_launcher", "length": 0.715,
                         "skipped_notes": {"Mag": "the donor's warhead is part of the Rodin body (no separate "
                                                  "mesh): it stays visible after firing"}},
    "crowbar": {"donor": "bat", "length": 0.603},
}

NO_PARTS_REASON = "not added: Hyper3D weapons get no attachments / separate magazine (user decision 2026-11-17)"
_IMG_ROLES = {"texture_diffuse": "BaseColor", "texture_normal": "Normal",
              "texture_metallic-texture_roughness": "MetalRough"}


def spec(name):
    """SPECS entry with the defaults filled in (source path, material name, attachments).
    VARIANTS: the donor's entry scaled to the variant's length."""
    if name in VARIANTS:
        v = VARIANTS[name]
        d = spec(v["donor"])
        k = v["length"] / d["length"]
        return {
            "generation_id": d["generation_id"], "rot": d["rot"], "pca": d.get("pca", False), "src": d["src"],
            "target_tris": d["target_tris"], "length": v["length"],
            "grip": tuple(c * k for c in d["grip"]),
            "markers": {m: tuple(c * k for c in p) for m, p in d["markers"].items()},
            "attachments": {}, "skipped_notes": v.get("skipped_notes", {}),
            "rodin": "%s (variant of the Rodin %s, x%.3f)" % (d["rodin"], v["donor"], k),
            "material": "M_%s_Rodin" % _camel(name),
        }
    s = dict(SPECS[name])
    s.setdefault("src", os.path.join("qa", "hyper3d_raw", name, name + "_rodin_pbr.glb"))
    s.setdefault("rodin", RODIN % name)
    s.setdefault("material", "M_%s_Rodin" % _camel(name))
    s.setdefault("attachments", {})
    s.setdefault("rot", [])
    s.setdefault("target_tris", 40000)
    return s


def _camel(name):
    return "".join(p.capitalize() for p in name.split("_"))


# ------------------------------------------------------------------------------------------------
def _project_path(rel):
    return os.path.join(G.PROJECT_DIR, rel)


def _raw_coords(me):
    import numpy as np
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def _orient(sp, me):
    """Rotation (4x4) from the raw Rodin mesh to the weapon axes: barrel +Y, up +Z."""
    import numpy as np
    m = Matrix.Identity(4)
    if sp.get("pca"):
        c = _raw_coords(me)
        c = c - c.mean(0)
        _, vec = np.linalg.eigh(np.cov(c.T))          # columns, ascending variance
        axes = [vec[:, 0].copy(), vec[:, 2].copy(), vec[:, 1].copy()]   # new X, Y, Z
        for a in axes:
            if a[np.argmax(np.abs(a))] < 0:            # deterministic sign
                a *= -1.0
        r = np.array(axes)
        if np.linalg.det(r) < 0:                       # proper rotation, never a mirror
            r[0] *= -1.0
        m = Matrix(r.tolist()).to_4x4()
    for ax, deg in sp["rot"]:
        m = Matrix.Rotation(math.radians(deg), 4, ax) @ m
    return m


def sample_points(name, path, n=80000, seed=7):
    """Measuring aid: the raw mesh oriented + scaled like build() does, shifted so that the rear face
    is y = 0 and the bottom face z = 0 (x stays centred as imported). Saves a subsample (.npy)."""
    import numpy as np
    sp = spec(name)
    raw = import_raw(name)
    co = _raw_coords(raw.data)
    rot = np.array(_orient(sp, raw.data).to_3x3())
    v = co @ rot.T
    s = sp["length"] / (v[:, 1].max() - v[:, 1].min())
    v *= s
    v[:, 1] -= v[:, 1].min()
    v[:, 2] -= v[:, 2].min()
    rng = np.random.default_rng(seed)
    sub = v[rng.choice(len(v), min(n, len(v)), replace=False)]
    np.save(path, sub)
    print("POINTS %s: scale=%.6f size=%s saved %d -> %s" % (name, s, np.round(v.max(0) - v.min(0), 4), len(sub), path))
    return v


def debug_markers(name, radius=0.003):
    """Red spheres at the marker positions of <name> (collection _TMP_MARKERS; clear_debug() removes them)."""
    root = bpy.data.objects[name]
    tmp = _coll("_TMP_MARKERS")
    m = bpy.data.materials.get("_tmp_marker_red") or bpy.data.materials.new("_tmp_marker_red")
    m.diffuse_color = (1, 0, 0, 1)
    m.use_nodes = True
    next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs[0].default_value = (1, 0, 0, 1)
    bpy.context.view_layer.update()
    for c in root.children:
        if c.type == 'EMPTY':
            me = bpy.data.meshes.new("_tmpm_" + c.name)
            bm = bmesh.new()
            bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=radius)
            bm.to_mesh(me)
            bm.free()
            me.materials.append(m)
            ob = bpy.data.objects.new("_tmpm_" + W.base_name(c.name), me)
            tmp.objects.link(ob)
            ob.location = c.matrix_world.translation


def clear_debug():
    tmp = bpy.data.collections.get("_TMP_MARKERS")
    if tmp is not None:
        for o in list(tmp.objects):
            d = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if isinstance(d, bpy.types.Mesh) and d.users == 0:
                bpy.data.meshes.remove(d)
        bpy.data.collections.remove(tmp)
    m = bpy.data.materials.get("_tmp_marker_red")
    if m is not None and m.users == 0:
        bpy.data.materials.remove(m)


def skipped(name):
    """{part: reason} for the Mag / Att_* parts of the procedural model that the Rodin model does not get."""
    sp = spec(name)
    orig = bpy.data.objects.get(name + "_lowpoly_orig")
    notes = sp.get("skipped_notes", {})
    parts = sorted({W.base_name(o.name) for o in orig.children_recursive}) if orig is not None else []
    return {p: notes.get(p, NO_PARTS_REASON) for p in parts
            if (p == "Mag" or p.startswith("Att_")) and p not in sp["attachments"]}


def _coll(name):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    return c


def _bbox(me):
    xs = [v.co.x for v in me.vertices]
    ys = [v.co.y for v in me.vertices]
    zs = [v.co.z for v in me.vertices]
    return Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))


def _tris(me):
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def _clear_custom_normals(ob):
    me = ob.data
    if not me.has_custom_normals:
        return "none"
    for attr in ("custom_normal",):
        if attr in me.attributes:
            me.attributes.remove(me.attributes[attr])
            if not me.has_custom_normals:
                return "attribute removed"
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob],
                                   selected_editable_objects=[ob]):
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    return "cleared" if not me.has_custom_normals else "STILL PRESENT"


def import_raw(name):
    """The Rodin mesh as downloaded, parked in HYPER3D_RAW (imported once)."""
    sp = spec(name)
    raw_name = name + "_rodin_raw"
    raw = bpy.data.objects.get(raw_name)
    if raw is not None:
        return raw
    src = _project_path(sp["src"])
    if not os.path.exists(src):
        raise RuntimeError("raw Rodin GLB missing: " + src)
    G.object_mode()
    before = set(bpy.data.objects)
    res = bpy.ops.import_scene.gltf(filepath=src)
    if 'FINISHED' not in res:
        raise RuntimeError("glTF import returned %r" % (res,))
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == 'MESH']
    if len(meshes) != 1:
        raise RuntimeError("expected one mesh in %s, got %r" % (src, [o.name for o in new]))
    coll = _coll(RAW_COLL)
    for o in new:
        G.link(o, coll)
        o.select_set(False)
    raw = meshes[0]
    raw.name = raw_name
    raw.location = RAW_PARK
    for o in new:
        if o is not raw:
            bpy.data.objects.remove(o, do_unlink=True)
    print("RAW imported:", raw.name, "tris", _tris(raw.data))
    return raw


def drop_raw(name):
    """Delete the parked raw import (its textures stay: the fitted material uses them)."""
    raw = bpy.data.objects.get(name + "_rodin_raw")
    if raw is None:
        return 0
    me = raw.data
    mats = list(me.materials)
    bpy.data.objects.remove(raw, do_unlink=True)
    if me.users == 0:
        bpy.data.meshes.remove(me)
    for m in mats:
        if m is not None and m.users == 0:
            bpy.data.materials.remove(m)
    return 1


def keep_original(name):
    """Rename the procedural root '<id>' to '<id>_lowpoly_orig' and park it in HYPER3D_ORIGINALS."""
    orig_name = name + "_lowpoly_orig"
    orig = bpy.data.objects.get(orig_name)
    if orig is not None:
        return orig
    old = bpy.data.objects.get(name)
    if old is None:
        raise RuntimeError("no procedural model %r to keep" % name)
    if old.get("gta_author") != W.AUTHOR:
        raise RuntimeError("%r is not the procedural weapon model (gta_author=%r)" % (name, old.get("gta_author")))
    old.name = orig_name
    coll = _coll(ORIG_COLL)
    for o in [old] + list(old.children_recursive):
        G.link(o, coll)
    old.location = G.slot(W.REGION, W.SLOTS[name]) + ORIG_LIFT
    return old


def restore_original(name):
    """Undo: delete the Rodin root and put the procedural model back under its own name."""
    G.object_mode()
    cur = bpy.data.objects.get(name)
    if cur is not None:
        if cur.get("gta_author") != AUTHOR:
            raise RuntimeError("%r is not a hyper3d model - not touching it" % name)
        G.delete_hierarchy(name)
    orig = bpy.data.objects.get(name + "_lowpoly_orig")
    if orig is None:
        raise RuntimeError("no kept original for %r" % name)
    orig.name = name
    coll = G.col(W.COLL)
    for o in [orig] + list(orig.children_recursive):
        G.link(o, coll)
    orig.location = G.slot(W.REGION, W.SLOTS[name])
    print("RESTORED procedural", name)
    return orig


def _purge_previous(name, mat_name):
    """Remove what earlier hyper3d builds of <name> left behind (orphan body meshes, the material and
    its '.001' copies), so the new material gets its clean contract name. Call after the old root is gone."""
    for me in list(bpy.data.meshes):
        if W.base_name(me.name) == name + "_rodin_body" and me.users == 0:
            bpy.data.meshes.remove(me)
    for m in list(bpy.data.materials):
        if W.base_name(m.name) == mat_name:
            bpy.data.materials.remove(m)


def _fit_body(name, spec, raw, root):
    me = raw.data.copy()
    me.name = name + "_rodin_body"
    ob = bpy.data.objects.new("Body", me)
    root.users_collection[0].objects.link(ob)
    ob.parent = root
    # 1) orientation: barrel +Y, up +Z
    rot = _orient(spec, raw.data)
    me.transform(rot)
    # 2) real size
    mn, mx = _bbox(me)
    s = spec["length"] / (mx.y - mn.y)
    me.transform(Matrix.Scale(s, 4))
    # 3) origin on the right-hand grip
    mn, mx = _bbox(me)
    gx, gy, gz = spec["grip"]
    origin = Vector((gx, mn.y + gy, mn.z + gz))
    me.transform(Matrix.Translation(-origin))
    me.update()
    fit = Matrix.Translation(-origin) @ Matrix.Scale(s, 4) @ rot      # raw mesh space -> asset space
    # 4) material: a copy of the Rodin material under a contract-style name, single-sided
    src_mat = raw.data.materials[0]
    mat = src_mat.copy()
    mat.name = spec["material"]
    mat.use_backface_culling = True
    for img in {n.image for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None}:
        role = _IMG_ROLES.get(W.base_name(img.name))
        if role:
            img.name = "T_%s_Rodin_%s" % (_camel(name), role)
    me.materials.clear()
    me.materials.append(mat)
    # 5) game budget. The dense Rodin surface is slightly lumpy; it only looks clean because of the
    #    smooth NORMALs Rodin stored in the GLB (imported as custom normals of the raw mesh). After the
    #    collapse-decimation those normals are transferred back from the untouched raw mesh, placed with
    #    an object matrix (so the normals are rotated correctly) - otherwise the flat slide shows dents,
    #    and the Rodin normal map was made for exactly these normals.
    cn = _clear_custom_normals(ob)
    # The glTF importer keeps the vertices split along every UV seam (the raw pistol: 463k verts,
    # 330k boundary edges). Decimating that tears the islands apart (cracks, dents), so weld the
    # coincident vertices first; UVs are per corner and stay intact (pistol: 250k verts, 0 boundary).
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
    hi.matrix_world = root.matrix_world @ fit
    t0 = _tris(me)
    try:
        mod = ob.modifiers.new("Decimate", 'DECIMATE')
        mod.decimate_type = 'COLLAPSE'
        mod.ratio = min(1.0, spec["target_tris"] / float(t0))
        mod.use_collapse_triangulate = True
        G.apply_modifiers(ob)
        G.shade_smooth(ob, 180.0)                      # all faces / edges smooth, normals come from the transfer
        dt = ob.modifiers.new("NormalsFromRodin", 'DATA_TRANSFER')
        dt.object = hi
        dt.use_object_transform = True
        dt.use_loop_data = True
        dt.data_types_loops = {'CUSTOM_NORMAL'}
        dt.loop_mapping = 'POLYINTERP_NEAREST'
        G.apply_modifiers(ob)
    finally:
        bpy.data.objects.remove(hi, do_unlink=True)      # the mesh stays: it is the raw object's data
    print("BODY %s: scale=%.6f origin(from rear/bottom)=%s imported_normals=%s welded verts %d -> %d, "
          "tris %d -> %d custom_normals=%s" % (
              name, s, tuple(round(c, 4) for c in (gx, gy, gz)), cn, v_split, v_weld, t0, _tris(ob.data),
              ob.data.has_custom_normals))
    return ob


def build(name):
    """Fit the Rodin model of <name> to the weapon contract (see module docstring)."""
    sp = spec(name)
    G.object_mode()
    cur = bpy.data.objects.get(name)
    if cur is not None and cur.get("gta_author") not in (AUTHOR, W.AUTHOR):
        raise RuntimeError("name collision: %r exists and is neither procedural nor hyper3d" % name)
    orig = keep_original(name) if (cur is None or cur.get("gta_author") == W.AUTHOR) else \
        bpy.data.objects.get(name + "_lowpoly_orig")
    if orig is None:
        raise RuntimeError("kept procedural model %s_lowpoly_orig is missing" % name)
    raw = import_raw(name)
    if bpy.data.objects.get(name) is not None:         # previous hyper3d build
        G.delete_hierarchy(name)
    _purge_previous(name, sp["material"])
    root = G.asset_root(name, W.COLL, G.slot(W.REGION, W.SLOTS[name]), rebuild=False)
    root["gta_author"] = AUTHOR
    root["hyper3d_generation"] = sp["generation_id"]
    root["hyper3d_source"] = sp["src"].replace("\\", "/")
    root.empty_display_size = 0.08
    _fit_body(name, sp, raw, root)
    for k, loc in sp["markers"].items():
        G.empty(k, root, loc, size=0.03, display='ARROWS')
    coll = root.users_collection[0]
    for att, delta in sp["attachments"].items():
        src = W.child(orig, att)
        if src is None:
            print("ATTACHMENT %s missing on %s - skipped" % (att, orig.name))
            continue
        ob = src.copy()
        ob.data = src.data.copy()
        coll.objects.link(ob)
        ob.parent = root
        ob.matrix_parent_inverse = src.matrix_parent_inverse.copy()
        ob.location = src.location + Vector(delta)
        ob.name = att
        ob.hide_render = False
        ob.hide_viewport = False
    bpy.context.view_layer.update()
    print("BUILT %s: children=%s skipped=%s" % (
        name, sorted(W.base_name(o.name) for o in root.children), sorted(skipped(name))))
    return root


def export(name):
    """validate -> GLB (gta/generated/models/weapons/<id>.glb) -> strip Blender name suffixes."""
    root = bpy.data.objects.get(name)
    if root is None or root.get("gta_author") != AUTHOR:
        raise RuntimeError("%r is not a hyper3d model" % name)
    info = G.validate(name)
    W.check_normals(name)
    path = G.export_glb(name, W.rel_path(name))
    n = W.fix_glb_names(path)
    nodes, mats = W.glb_names(path)
    print("GLB %s: renamed=%d nodes=%s materials=%s" % (name, n, nodes, mats))
    info["path"] = path
    return info


def update_manifest(name):
    """Replace only this weapon's entry in models/weapons/manifest.json (read by wpn_check_models.gd)."""
    sp = spec(name)
    d = W.describe(name)
    d["source"] = "Hyper3D Rodin (%s), generation %s; fitted by tools/blender/assets/hyper3d_weapons.py" % (
        sp["rodin"], sp["generation_id"])
    d["skipped_parts"] = skipped(name)
    p = os.path.join(G.MODELS_DIR, "weapons", "manifest.json")
    with open(p, encoding="utf-8") as f:
        m = json.load(f)
    ws = m["weapons"]
    idx = next(i for i, w in enumerate(ws) if w.get("id") == name)
    ws[idx] = d
    with open(p, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1)
    print("MANIFEST %s updated: tris=%d size=%s materials=%s markers=%s" % (
        name, d["tris"], d["size"], d["materials"], sorted(d["markers"])))
    return d
