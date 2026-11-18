"""hyper3d_characters.py - Hyper3D Rodin people for Halcyon Bay (EXPERIMENT, branch hyper3d-models).

NOT part of the Fable 5.2 benchmark build (the benchmark prompt forbids external 3D generation).
Replaces the modular procedural humanoid (tools/blender/assets/characters.py, 64 parts) by eight whole
Rodin characters on the SAME frozen 20-bone skeleton (docs/CHARACTERS.md section 1): animator, ragdoll
and the Blender clips keep working because the rest pose / bone names / roll are copied from the
procedural armature ('Armature' under the root 'humanoid', the contract source of truth).

Run inside ONE execute_blender_code call (atomic):

    import sys, importlib
    P = r"G:\\YouTube\\Fable 5.2 Effort Test GTA\\Ultracode\\tools\\blender"
    for p in (P, P + r"\\assets"):
        if p not in sys.path: sys.path.append(p)
    import gta_bl as G; importlib.reload(G)
    import hyper3d_characters as HP; importlib.reload(HP)
    G.assert_master()
    HP.build("player_m"); HP.export("player_m"); HP.drop_raw("player_m"); G.save()
    HP.export_humanoid()          # characters/humanoid.glb = player_m + the Idle / Walk / Run clips

What build(<id>) does:
1. imports the Rodin GLB (qa/hyper3d_raw/<id>/<id>_rodin_pbr.glb, generated in Quad mode, A-pose),
   turns it to face +Y (Blender; = -Z in Godot), scales it to 1.80 m, feet on z = 0, torso on x = y = 0,
   welds the UV-seam split vertices, decimates to BUDGET triangles, smooth-by-angle shading (the refs
   are low-poly, like the cars),
2. measures the A-pose joints on the mesh (slices): wrist / finger tips -> arm direction and length,
   knee / thigh / ankle centres and the toe -> legs, torso / neck / head centres -> spine,
3. builds a BIND armature: the contract bones moved onto those joints, the arm chains turned down by
   the measured A-pose angle (the contract frames rotated, so bone roll stays consistent), no
   connections, no scale inheritance; parents the mesh with automatic (heat) weights + fix-ups
   (head / neck clean-up, limit 4, normalise, smoothing at the joints),
4. CONFORMS: poses the bind armature so every bone lands exactly on its contract rest bone (position,
   orientation, length via pose scale Y) and applies the modifier -> the mesh now lies in the contract
   T-pose with contract proportions,
5. re-parents the mesh to '<id>:Armature' (a copy of the contract armature data) with the same
   vertex groups, splits the head faces into '<id>:Head' (first-person: shadow-only head) and adds
   '<id>:Body_LOD1' (LOD_RATIO of the triangles, CharacterVisual.set_lod).
"""
import bpy
import bmesh
import math
import os
import re
import io
import contextlib
import logging
from mathutils import Vector, Matrix, Quaternion

import gta_bl as G

AUTHOR = "hyper3d"
COLL = "Characters"
RAW_COLL = "HYPER3D_RAW"
SEP = ":"
CONTRACT_ROOT = "humanoid"           # procedural humanoid root (kept: its Armature is the contract)
CONTRACT_ARM = "Armature"
HEIGHT = 1.80
BUDGET = 11500                       # Body + Head triangles (user: <= 12k per character)
LOD_RATIO = 0.25
SMOOTH_ANGLE = 35.0
TEX_MAX = 2048
CLIP_PREFIX = "Humanoid_"

RODIN = "rodin_generate Gen-2.5-High, mesh_mode Quad, texture_delight, refs People/%s main + opposite"
IDS = ("player_m", "businessman", "athlete_f", "firefighter", "gangster", "pedestrian_f", "punk", "police_officer")
SPECS = {
    "player_m": {"generation_id": "de24b5ac-4ccd-4605-8954-85b6bb2a411c", "body": "m"},
    "businessman": {"generation_id": "6cae1a46-7062-44b0-a9d4-7b40e464cbfd", "body": "m"},
    "athlete_f": {"generation_id": "332eb139-78c2-49b9-9ab9-74207deddec3", "body": "f"},
    "firefighter": {"generation_id": "ca3d6030-229b-4dfb-b4c7-64275040ff1d", "body": "m"},
    "gangster": {"generation_id": "a42af758-6643-4987-adf4-41c9dc8a82ec", "body": "m"},
    "pedestrian_f": {"generation_id": "46843225-2592-46d0-86d0-fdcb0887e1f6", "body": "f"},
    "punk": {"generation_id": "eeeab10d-2902-4a4f-854a-15a81024383e", "body": "m"},
    "police_officer": {"generation_id": "98ff34c0-6891-4b4b-9f9e-b8f79bee7252", "body": "m"},
}
_IMG_ROLES = {"texture_diffuse": "BaseColor", "texture_normal": "Normal",
              "texture_metallic-texture_roughness": "MetalRough"}

# contract fractions along the arm (shoulder joint -> finger tip, docs/CHARACTERS.md section 1)
ARM_LEN = 0.79 - 0.185
F_ELBOW = (0.45 - 0.185) / ARM_LEN
F_WRIST = (0.69 - 0.185) / ARM_LEN


def spec(name):
    s = dict(SPECS[name])
    s.setdefault("src", os.path.join("qa", "hyper3d_raw", name, name + "_rodin_pbr.glb"))
    s.setdefault("rot", [("Z", 180.0)])           # raw Rodin people face -Y
    s.setdefault("material", "M_%s_Rodin" % _camel(name))
    s.setdefault("rodin", RODIN % name)
    s.setdefault("slot", 2 + IDS.index(name))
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


def _coords(me):
    import numpy as np
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def _tris(me):
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def _ctx(active, selected):
    return bpy.context.temp_override(object=active, active_object=active, selected_objects=selected,
                                     selected_editable_objects=selected)


def contract_armature():
    arm = bpy.data.objects.get(CONTRACT_ARM)
    if arm is None or arm.type != 'ARMATURE' or len(arm.data.bones) != 20:
        raise RuntimeError("contract armature '%s' (20 bones) missing" % CONTRACT_ARM)
    return arm


# ------------------------------------------------------------------------------------------------
# raw import / preparation
# ------------------------------------------------------------------------------------------------
def import_raw(name):
    raw = bpy.data.objects.get(name + "_rodin_raw")
    if raw is not None:
        return raw
    sp = spec(name)
    src = os.path.join(G.PROJECT_DIR, sp["src"])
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
    raw = meshes[0]
    coll = _coll(RAW_COLL)
    for o in new:
        G.link(o, coll)
        o.select_set(False)
    raw.parent = None
    for o in new:
        if o is not raw:
            bpy.data.objects.remove(o, do_unlink=True)
    raw.name = name + "_rodin_raw"
    raw.matrix_world = Matrix.Translation((0.0, 0.0, 300.0)) @ raw.matrix_world
    return raw


def drop_raw(name):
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


def _make_material(name, sp, raw):
    src = raw.data.materials[0]
    for m in list(bpy.data.materials):
        if base_name(m.name) == sp["material"] and m.users == 0:
            bpy.data.materials.remove(m)
    mat = src.copy()
    mat.name = sp["material"]
    for img in {n.image for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None}:
        role = _IMG_ROLES.get(base_name(img.name))
        if role:
            target = "T_%s_Rodin_%s" % (_camel(name), role)
            stale = bpy.data.images.get(target)
            if stale is not None and stale is not img and stale.users == 0:
                bpy.data.images.remove(stale)
            img.name = target
        w, h = img.size
        if max(w, h) > TEX_MAX:
            img.scale(TEX_MAX, TEX_MAX)
            if img.packed_file is not None:
                img.pack()
    return mat


def _clear_custom_normals(ob):
    me = ob.data
    if not me.has_custom_normals:
        return
    if "custom_normal" in me.attributes:
        me.attributes.remove(me.attributes["custom_normal"])
    if me.has_custom_normals:
        with _ctx(ob, [ob]):
            bpy.ops.mesh.customdata_custom_splitnormals_clear()


def neck_height(co):
    """z of the narrowest slice between the shoulders and the chin (|x| < 0.3, 1 cm slices) of a mesh that
    stands on z = 0. Hats / helmets / a mohawk do not move it, so it fixes the body size."""
    import numpy as np
    zs = np.arange(1.0, 1.80, 0.01)
    w = []
    for z in zs:
        s = co[(np.abs(co[:, 2] - z) < 0.006) & (np.abs(co[:, 0]) < 0.3)]
        w.append(s[:, 0].max() - s[:, 0].min() if len(s) >= 4 else 0.0)
    w = np.array(w)
    # shoulder line: going up from z 1.2 the first slice narrower than 0.38 m (a wide hat brim or helmet
    # higher up must not count as shoulders)
    top_sh = 0
    for i in range(int(round(0.2 / 0.01)), len(zs)):
        if 0.0 < w[i] < 0.38:
            top_sh = i - 1
            break
    upper = np.arange(top_sh + 1, min(len(zs), top_sh + 36))     # neck + head: 35 cm above the shoulders
    upper = upper[w[upper] > 0.0]
    if len(upper) < 3:
        return None
    above = upper[upper >= top_sh + 9]                 # skip the slanting shoulder top (8 cm)
    if len(above) == 0:
        return None
    head = above[int(np.argmax(w[above]))]             # widest slice above that = the head
    between = np.arange(top_sh + 1, head)
    between = between[w[between] > 0.0]
    if len(between) == 0:
        return None
    return float(zs[between[int(np.argmin(w[between]))]])


# Neck height of player_m at 1.80 m (the pilot, validated in game; neck_height() of its mesh): every
# character is scaled so that its neck sits there - a cap, helmet or mohawk then adds to the height.
NECK_Z = 1.53


def _prepared_mesh(name, sp, raw, coll):
    """Raw Rodin mesh -> object '<id>_h3d_work' (no parent, origin = world origin): facing +Y, 1.80 m,
    feet on z = 0, torso centred, welded, decimated, shaded."""
    import numpy as np
    me = raw.data.copy()
    me.name = name + "_h3d_work"
    ob = bpy.data.objects.new(name + "_h3d_work", me)
    coll.objects.link(ob)
    rot = Matrix.Identity(4)
    for ax, deg in sp["rot"]:
        rot = Matrix.Rotation(math.radians(deg), 4, ax) @ rot
    me.transform(rot)
    co = _coords(me)
    s = HEIGHT / (co[:, 2].max() - co[:, 2].min())
    me.transform(Matrix.Scale(s, 4))
    co = _coords(me)
    zmin = co[:, 2].min()
    torso = co[(co[:, 2] > zmin + 0.95) & (co[:, 2] < zmin + 1.35)]
    torso = torso[np.abs(torso[:, 0]) < 0.17]
    off = Vector(((co[:, 0].max() + co[:, 0].min()) * 0.5, (torso[:, 1].max() + torso[:, 1].min()) * 0.5, zmin))
    me.transform(Matrix.Translation(-off))
    nz = neck_height(_coords(me))
    s2 = (NECK_Z / nz) if (NECK_Z and nz) else 1.0
    me.transform(Matrix.Scale(s2, 4))                  # about the feet / centre line
    print("   neck at %.3f m -> extra scale %.3f (height incl. head-wear %.3f m)" % (
        nz or 0.0, s2, HEIGHT * s2))
    me.materials.clear()
    me.materials.append(_make_material(name, sp, raw))
    _clear_custom_normals(ob)
    bm = bmesh.new()
    bm.from_mesh(me)
    v0 = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-6)
    v1 = len(bm.verts)
    bm.to_mesh(me)
    bm.free()
    t0 = _tris(me)
    mod = ob.modifiers.new("Decimate", 'DECIMATE')
    mod.decimate_type = 'COLLAPSE'
    mod.ratio = min(1.0, BUDGET / float(t0))
    mod.use_collapse_triangulate = True
    G.apply_modifiers(ob)
    ob.data.validate()
    G.shade_smooth(ob, SMOOTH_ANGLE)
    print("PREP %s: scale %.4f, verts %d -> %d welded, tris %d -> %d" % (name, s, v0, v1, t0, _tris(ob.data)))
    return ob


# ------------------------------------------------------------------------------------------------
# joint measurement (A-pose)
# ------------------------------------------------------------------------------------------------
def measure(ob):
    """A-pose joints of the prepared mesh (Blender axes: x = character's right, y = forward, z = up)."""
    import numpy as np
    co = _coords(ob.data)
    out = {}

    def band(z, dz=0.025, xmin=None, xmax=None):
        m = np.abs(co[:, 2] - z) < dz
        if xmin is not None:
            m &= co[:, 0] > xmin
        if xmax is not None:
            m &= co[:, 0] < xmax
        return co[m]

    def centre(pts):
        return Vector(((pts[:, 0].max() + pts[:, 0].min()) * 0.5, (pts[:, 1].max() + pts[:, 1].min()) * 0.5, 0.0))

    for s, side in ((-1.0, "L"), (1.0, "R")):
        lo, hi = (None, -0.015) if s < 0 else (0.015, None)
        # legs: thigh (z 0.78), knee (0.50), ankle (0.13); toe = forward-most sole point
        for key, z in (("hip", 0.80), ("knee", 0.50), ("ankle", 0.09)):     # ankle at the contract height
            pts = band(z, 0.03, lo, hi)
            pts = pts[np.abs(pts[:, 0]) < 0.30]
            c = centre(pts)
            out["%s_%s" % (key, side)] = Vector((c.x, c.y, z))
        sole = co[(co[:, 2] < 0.06) & (s * co[:, 0] > 0.0)]
        out["toe_" + side] = Vector((out["ankle_" + side].x, float(sole[:, 1].max()), 0.018))
        # arm: the outermost point (x) between the knees and the shoulders is on the hand in the A-pose;
        # the finger tip = the farthest point along shoulder -> that point, within 10 cm of that line
        # (the farthest point overall can be on wide trousers / a coat hem: gangster, punk, firefighter)
        j = Vector((s * 0.185, 0.0, 1.405))
        cand = co[(s * co[:, 0] > 0.22) & (co[:, 2] < 1.40) & (co[:, 2] > 0.55)]
        outer = cand[int(np.argmax(s * cand[:, 0]))]
        d = outer - np.array(j)
        d /= np.linalg.norm(d)
        rel = cand - np.array(j)
        t = rel @ d
        perp = np.linalg.norm(rel - t[:, None] * d, axis=1)
        tube = (perp < 0.10) & (t > 0.0)
        tip = Vector(cand[tube][int(np.argmax(t[tube]))].tolist())
        out["shoulder_" + side] = j
        out["tip_" + side] = tip
    for key, z in (("hips", 0.94), ("spine", 1.06), ("chest", 1.22), ("neck", 1.455), ("head", 1.53),
                   ("head_top", 1.75)):
        pts = band(z, 0.025)
        pts = pts[np.abs(pts[:, 0]) < 0.17]
        c = centre(pts)
        out[key] = Vector((0.0, c.y, z))
    return out


def _arm_rotation(side_sign, shoulder, tip):
    """Rotation that turns the contract arm direction (+-X) onto the measured A-pose arm."""
    a = Vector((side_sign, 0.0, 0.0))
    b = (tip - shoulder).normalized()
    return a.rotation_difference(b).to_matrix().to_4x4(), (tip - shoulder).length


# ------------------------------------------------------------------------------------------------
# armatures
# ------------------------------------------------------------------------------------------------
def _copy_armature(name_obj, coll, parent=None):
    src = contract_armature()
    data = src.data.copy()
    data.name = name_obj + "_data"
    ob = bpy.data.objects.new(name_obj, data)
    coll.objects.link(ob)
    if parent is not None:
        ob.parent = parent
    return ob


def _bind_armature(name, coll, joints):
    """Bind armature: contract bones moved onto the measured A-pose joints (rest = the mesh's pose)."""
    arm = _copy_armature(name + "_h3d_bind", coll)
    bpy.context.view_layer.update()
    src = contract_armature().data
    rest = {b.name: b.matrix_local.copy() for b in src.bones}
    clen = {b.name: b.length for b in src.bones}
    arm_rot = {}
    arm_len = {}
    for s, side in ((-1.0, "L"), (1.0, "R")):
        arm_rot[side], arm_len[side] = _arm_rotation(s, joints["shoulder_" + side], joints["tip_" + side])
    # head positions + rotation per bone
    want = {}
    for side in ("L", "R"):
        j, r, ln = joints["shoulder_" + side], arm_rot[side], arm_len[side]
        d = (joints["tip_" + side] - j).normalized()
        want["Shoulder_" + side] = (rest["Shoulder_" + side].to_translation(), Matrix.Identity(4), None)
        want["UpperArm_" + side] = (j, r, ln * F_ELBOW)
        want["LowerArm_" + side] = (j + d * ln * F_ELBOW, r, ln * (F_WRIST - F_ELBOW))
        want["Hand_" + side] = (j + d * ln * F_WRIST, r, ln * (1.0 - F_WRIST))
        hip, knee, ank, toe = (joints["hip_" + side], joints["knee_" + side], joints["ankle_" + side],
                               joints["toe_" + side])
        hip_j = Vector((hip.x, hip.y, 0.92))
        for bone, h, t in (("UpperLeg_" + side, hip_j, knee), ("LowerLeg_" + side, knee, ank)):
            want[bone] = (h, Vector((0.0, 0.0, -1.0)).rotation_difference(t - h).to_matrix().to_4x4(), (t - h).length)
        foot_dir_c = (rest["Foot_" + side].to_3x3() @ Vector((0.0, 1.0, 0.0)))
        want["Foot_" + side] = (ank, foot_dir_c.rotation_difference(toe - ank).to_matrix().to_4x4(), (toe - ank).length)
    chain = (("Hips", "hips", "spine"), ("Spine", "spine", "chest"), ("Chest", "chest", "neck"),
             ("Neck", "neck", "head"), ("Head", "head", "head_top"))
    for bone, a, b in chain:
        h, t = joints[a], joints[b]
        rot = Vector((0.0, 0.0, 1.0)).rotation_difference(t - h).to_matrix().to_4x4()
        want[bone] = (h, rot, clen[bone] if bone == "Head" else (t - h).length)
    want["Root"] = (Vector((0.0, 0.0, 0.0)), Matrix.Identity(4), None)
    vl = bpy.context.view_layer
    for o in vl.objects:
        o.select_set(False)
    arm.select_set(True)
    vl.objects.active = arm
    with _ctx(arm, [arm]):
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            eb = arm.data.edit_bones
            if arm.mode != 'EDIT' or len(eb) != 20:
                raise RuntimeError("bind armature not in edit mode (%s, %d edit bones)" % (arm.mode, len(eb)))
            for b in eb:
                b.use_connect = False
            for b in eb:
                head, r, ln = want[b.name]
                m3 = r.to_3x3() @ rest[b.name].to_3x3()
                mtx = m3.to_4x4()
                mtx.translation = head
                b.matrix = mtx
                b.length = ln if ln else clen[b.name]
                b.inherit_scale = 'NONE'
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')
    return arm


def _parent_auto(ob, arm):
    """Automatic (bone heat) weights; returns the number of vertices without any weight."""
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    with _ctx(arm, [ob, arm]):
        bpy.ops.object.parent_set(type='ARMATURE_AUTO')
    ob.select_set(False)
    arm.select_set(False)
    me = ob.data
    empty = sum(1 for v in me.vertices if not any(g.weight > 1e-4 for g in v.groups))
    return empty


def read_weights(ob):
    """(n_verts x n_groups) numpy weights + group names."""
    import numpy as np
    names = [g.name for g in ob.vertex_groups]
    W = np.zeros((len(ob.data.vertices), len(names)))
    for v in ob.data.vertices:
        for g in v.groups:
            W[v.index, g.group] = g.weight
    return W, names


def write_weights(ob, W, names):
    import numpy as np
    vg = ob.vertex_groups
    allv = list(range(len(ob.data.vertices)))
    for j, n in enumerate(names):
        g = vg.get(n) or vg.new(name=n)
        g.remove(allv)
        nz = np.nonzero(W[:, j] > 1e-4)[0]
        for i in nz:
            g.add([int(i)], float(W[i, j]), 'REPLACE')


def smooth_weights(ob, W, factor=0.4, repeat=3):
    """Laplacian smoothing of the weights over the mesh edges (heat weights are sharp at the joints)."""
    import numpy as np
    me = ob.data
    ev = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    n = len(me.vertices)
    deg = np.bincount(ev.ravel(), minlength=n).astype(float)
    deg[deg == 0] = 1.0
    for _ in range(repeat):
        acc = np.zeros_like(W)
        np.add.at(acc, ev[:, 0], W[ev[:, 1]])
        np.add.at(acc, ev[:, 1], W[ev[:, 0]])
        W = (1.0 - factor) * W + factor * acc / deg[:, None]
    return W


def limit_normalize(W, limit=4):
    import numpy as np
    if W.shape[1] > limit:
        idx = np.argsort(-W, axis=1)[:, limit:]
        np.put_along_axis(W, idx, 0.0, axis=1)
    s = W.sum(1)
    s[s == 0] = 1.0
    return W / s[:, None]


def _fix_weights(ob, bind=None):
    """Clean-ups after bone heat: no weights on Root; everything above the chin = Head (bone heat leaks
    hair / ears into the shoulders); arms never weight the other side; Laplacian smoothing at the joints;
    limit 4; normalise. Returns the number of vertices left without any weight."""
    import numpy as np
    W, names = read_weights(ob)
    co = _coords(ob.data)
    col = {n: i for i, n in enumerate(names)}
    if "Root" in col:
        W[:, col["Root"]] = 0.0
    if "Head" in col:
        top = co[:, 2] > 1.58
        W[top, :] = 0.0
        W[top, col["Head"]] = 1.0
    for side, sgn in (("_L", -1.0), ("_R", 1.0)):
        wrong = (co[:, 0] * sgn) < -0.05
        for n in names:
            if n.endswith(side):
                W[wrong, col[n]] = 0.0
    W = smooth_weights(ob, W)
    W = limit_normalize(W)
    write_weights(ob, W, names)
    return int((W.sum(1) < 1e-4).sum())


def _conform(ob, bind):
    """Pose the bind armature onto the contract rest pose and bake it into the mesh."""
    src = contract_armature().data
    rest = {b.name: (b.matrix_local.copy(), b.length) for b in src.bones}
    order = []

    def walk(b):
        order.append(b.name)
        for c in b.children:
            walk(c)
    for b in bind.data.bones:
        if b.parent is None:
            walk(b)
    for bn in order:
        pb = bind.pose.bones[bn]
        m_c, len_c = rest[bn]
        sy = len_c / max(bind.data.bones[bn].length, 1e-6)
        pb.matrix = m_c @ Matrix.Diagonal((1.0, sy, 1.0, 1.0))
        bpy.context.view_layer.update()
    G.apply_modifiers(ob)
    for pb in bind.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)


def _split_head(name, body, arm, coll):
    """Faces whose vertices are all >= 50 % Head go into '<id>:Head' (first-person head hiding)."""
    me = body.data
    head = body.vertex_groups.get("Head")
    if head is None:
        return None
    hw = {}
    for v in me.vertices:
        for g in v.groups:
            if g.group == head.index:
                hw[v.index] = g.weight
    hm = me.copy()
    hob = bpy.data.objects.new(name + SEP + "Body_Head", hm)     # not "Head": that is a bone name
    coll.objects.link(hob)
    for o, keep_head in ((body, False), (hob, True)):
        bm = bmesh.new()
        bm.from_mesh(o.data)
        kill = [f for f in bm.faces if all(hw.get(v.index, 0.0) >= 0.5 for v in f.verts) != keep_head]
        bmesh.ops.delete(bm, geom=kill, context='FACES')
        loose = [v for v in bm.verts if not v.link_faces]
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
        bm.to_mesh(o.data)
        bm.free()
        o.data.update()
    for g in list(hob.vertex_groups):
        pass
    _attach(hob, arm)
    return hob


def _attach(ob, arm):
    ob.parent = arm
    ob.matrix_parent_inverse = Matrix.Identity(4)
    ob.matrix_basis = Matrix.Identity(4)
    for m in list(ob.modifiers):
        if m.type == 'ARMATURE':
            ob.modifiers.remove(m)
    mod = ob.modifiers.new("Armature", 'ARMATURE')
    mod.object = arm


# ------------------------------------------------------------------------------------------------
# build / export
# ------------------------------------------------------------------------------------------------
def build(name):
    sp = spec(name)
    G.object_mode()
    contract_armature()
    if bpy.data.objects.get(name) is not None:
        if bpy.data.objects[name].get("gta_author") != AUTHOR:
            raise RuntimeError("name collision: %r exists and is not a hyper3d character" % name)
        G.delete_hierarchy(name)
    for o in [o for o in bpy.data.objects if o.name.startswith(name + "_h3d_")]:
        d = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if d is not None and d.users == 0:
            (bpy.data.meshes if isinstance(d, bpy.types.Mesh) else bpy.data.armatures).remove(d)
    raw = import_raw(name)
    coll = G.col(COLL)
    work = _prepared_mesh(name, sp, raw, coll)
    joints = measure(work)
    print("JOINTS %s: %s" % (name, {k: tuple(round(c, 3) for c in v) for k, v in joints.items()}))
    bind = _bind_armature(name, coll, joints)
    empty = _parent_auto(work, bind)
    print("   bone heat: %d vertices without weights" % empty)
    empty = _fix_weights(work, bind)
    print("   after fix-ups: %d vertices without weights" % empty)
    _conform(work, bind)
    # final rig
    root = G.asset_root(name, COLL, G.slot("characters", sp["slot"]), rebuild=False)
    root["gta_author"] = AUTHOR
    root["hyper3d_generation"] = sp["generation_id"]
    root["hyper3d_source"] = sp["src"].replace("\\", "/")
    root["body"] = sp["body"]
    arm = _copy_armature(name + SEP + "Armature", coll, parent=root)
    full = work.copy()
    full.data = work.data.copy()
    coll.objects.link(full)
    work.name = name + SEP + "Body"
    work.data.name = name + "_h3d_Body"
    _attach(work, arm)
    head = _split_head(name, work, arm, coll)
    if head is not None:
        head.data.name = name + "_h3d_Head"
    # LOD1 from the whole (un-split) body
    lod = full
    lod.name = name + SEP + "Body_LOD1"
    lod.data.name = name + "_h3d_Body_LOD1"
    t0 = _tris(lod.data)
    mod = lod.modifiers.new("Decimate", 'DECIMATE')
    mod.decimate_type = 'COLLAPSE'
    mod.ratio = LOD_RATIO
    mod.use_collapse_triangulate = True
    G.apply_modifiers(lod)
    lod.data.validate()
    G.shade_smooth(lod, SMOOTH_ANGLE)
    _attach(lod, arm)
    lod.hide_render = True
    lod.hide_set(True)
    G.delete_hierarchy(bind.name)
    bpy.context.view_layer.update()
    print("BUILT %s: Body %d tris, Head %d tris, Body_LOD1 %d tris (from %d)" % (
        name, _tris(work.data), _tris(head.data) if head else 0, _tris(lod.data), t0))
    return root


def _strip_prefix(path, prefix):
    import json
    import struct
    with open(path, "rb") as f:
        data = f.read()
    clen, _ = struct.unpack_from("<I4s", data, 12)
    js = json.loads(data[20:20 + clen].decode("utf-8"))
    rest = data[20 + clen:]
    n = 0
    for key in ("nodes", "meshes", "skins"):
        for item in js.get(key, []):
            nm = item.get("name", "")
            if nm.startswith(prefix):
                item["name"] = nm[len(prefix):]
                n += 1
    out = json.dumps(js, separators=(",", ":")).encode("utf-8")
    out += b" " * ((4 - len(out) % 4) % 4)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(out) + len(rest)))
        f.write(struct.pack("<I4s", len(out), b"JSON"))
        f.write(out)
        f.write(rest)
    os.replace(tmp, path)
    return js


def _export(root_name, rel_path, clips):
    G.object_mode()
    root = bpy.data.objects[root_name]
    path = os.path.join(G.MODELS_DIR, rel_path.replace("/", os.sep))
    vl = bpy.context.view_layer
    objs = G.children_of(root)
    prev_sel = [o for o in vl.objects if o.select_get()]
    saved = root.location.copy()
    unhid = []
    try:
        for o in prev_sel:
            o.select_set(False)
        root.location = (0.0, 0.0, 0.0)
        for o in objs:
            if o.hide_viewport or (o.name in vl.objects and o.hide_get()):
                unhid.append((o, o.hide_viewport, o.hide_get()))
                o.hide_viewport = False
                o.hide_set(False)
            o.select_set(True)
        vl.objects.active = root
        vl.update()
        props = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
        wanted = {
            "filepath": path, "export_format": 'GLB', "use_selection": True, "export_apply": True,
            "export_yup": True, "export_animations": bool(clips), "export_cameras": False, "export_lights": False,
            "export_extras": True, "export_texcoords": True, "export_normals": True,
            "export_materials": 'EXPORT', "export_skins": True, "export_morph": False,
            "use_visible": False, "check_existing": False,
            "export_animation_mode": 'ACTIONS', "export_force_sampling": True, "export_bake_animation": False,
            "export_anim_single_armature": False, "export_reset_pose_bones": True,
            "export_optimize_animation_size": False, "export_nla_strips": True,
        }
        logging.disable(logging.INFO)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                res = bpy.ops.export_scene.gltf(**{k: v for k, v in wanted.items() if k in props})
        finally:
            logging.disable(logging.NOTSET)
        if 'FINISHED' not in res:
            raise RuntimeError("glTF export returned %r" % (res,))
    finally:
        root.location = saved
        for o, hv, hs in unhid:
            o.hide_viewport = hv
            o.hide_set(hs)
        for o in objs:
            o.select_set(False)
        for o in prev_sel:
            o.select_set(True)
    js = _strip_prefix(path, root_name + SEP)
    print("EXPORTED %s (%d bytes): nodes %s, anims %s" % (path, os.path.getsize(path),
          [n.get("name") for n in js.get("nodes", [])], [a.get("name") for a in js.get("animations", [])]))
    return path


def _set_clips(arm, on):
    """Copy (on) / remove (off) the contract armature's muted NLA clip tracks on `arm`."""
    src = contract_armature().animation_data
    if arm.animation_data is None:
        arm.animation_data_create()
    ad = arm.animation_data
    for t in list(ad.nla_tracks):
        ad.nla_tracks.remove(t)
    if not on or src is None:
        return 0
    n = 0
    for t in src.nla_tracks:
        for s in t.strips:
            if s.action is None or not s.action.name.startswith(CLIP_PREFIX):
                continue
            nt = ad.nla_tracks.new()
            nt.name = t.name
            ns = nt.strips.new(s.name, int(s.frame_start), s.action)
            nt.mute = True
            n += 1
    return n


def export(name):
    arm = bpy.data.objects[name + SEP + "Armature"]
    _set_clips(arm, False)
    G.validate(name)
    return _export(name, "characters/%s.glb" % name, clips=False)


def export_humanoid(name="player_m"):
    """characters/humanoid.glb = <name> + the Idle / Walk / Run clips (bones + clips source of
    CharacterVisual; the procedural 64-part model is gone from the game)."""
    arm = bpy.data.objects[name + SEP + "Armature"]
    n = _set_clips(arm, True)
    try:
        return _export(name, "characters/humanoid.glb", clips=n > 0)
    finally:
        _set_clips(arm, False)


# ------------------------------------------------------------------------------------------------
# QA
# ------------------------------------------------------------------------------------------------
POSES = {
    # bone: (axis in MODEL space, degrees) - applied over the rest pose like pose_bone_model() in Godot
    "bend90": {"LowerArm_L": ("Z", 90.0), "LowerArm_R": ("Z", -90.0), "UpperArm_L": ("Y", 90.0),
               "UpperArm_R": ("Y", -90.0), "UpperLeg_L": ("X", 90.0), "LowerLeg_R": ("X", -90.0)},
    "bend-90": {"LowerArm_L": ("Y", -90.0), "UpperArm_R": ("X", 90.0), "UpperLeg_R": ("X", -60.0),
                "LowerLeg_L": ("X", -90.0), "Neck": ("X", 30.0)},
    "seated": {"UpperLeg_L": ("X", 90.0), "UpperLeg_R": ("X", 90.0), "LowerLeg_L": ("X", -90.0),
               "LowerLeg_R": ("X", -90.0), "UpperArm_L": ("Z", -75.0), "UpperArm_R": ("Z", 75.0),
               "LowerArm_L": ("X", -25.0), "LowerArm_R": ("X", -25.0)},
    "relaxed": {"UpperArm_L": ("Y", -76.0), "UpperArm_R": ("Y", 76.0)},     # arms down at the sides
}


def set_pose(name, pose=None):
    """Model-space rotations over the rest pose (pose None = rest)."""
    arm = bpy.data.objects[name + SEP + "Armature"]
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    if not pose:
        return
    spec_ = POSES[pose] if isinstance(pose, str) else pose
    order = [b.name for b in arm.data.bones]
    for bn in order:
        if bn not in spec_:
            continue
        ax, deg = spec_[bn]
        pb = arm.pose.bones[bn]
        rot = Matrix.Rotation(math.radians(deg), 4, ax)
        m = pb.matrix.copy()
        loc = m.to_translation()
        m = rot @ m
        m.translation = loc
        pb.matrix = m
        bpy.context.view_layer.update()
