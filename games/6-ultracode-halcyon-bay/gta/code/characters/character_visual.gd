class_name CharacterVisual
extends Node3D
## Visual of the shared humanoid (docs/ARCHITECTURE.md 6.3, docs/CHARACTERS.md).
##
## Branch hyper3d-models: the modular procedural body (64 parts) is replaced by eight whole Hyper3D Rodin
## characters (tools/blender/assets/hyper3d_characters.py) on the SAME frozen 20-bone skeleton:
##     res://gta/generated/models/characters/<model>.glb      one per character (Body, Body_Head, Body_LOD1)
##     res://gta/generated/models/characters/humanoid.glb     player_m + the Idle / Walk / Run clips:
##                                                            source of the bones and the clips
## Every character gets its own 20-bone Skeleton3D plus MeshInstance3Ds for its model's meshes (the
## meshes and Skins of a model are loaded once and shared). The Rodin textures are baked: there is no
## per-character recolouring any more, the look is the model.
##
## Typical use (unchanged):
##     var v := preload("res://gta/scenes/characters/humanoid.tscn").instantiate()
##     add_child(v)
##     v.randomize_appearance("civilian_f", my_seed)        # or v.apply_appearance({...})
##     animator.setup(v.get_skeleton())
##     gun.reparent(v.get_bone_attachment("Hand_R"))
##
## Appearance dictionaries keep every old key (body, skin, hair, top, outfit ... - saves and callers keep
## working) plus "model" (one of MODELS). A dictionary without a valid "model" (old saves, callers that
## only set top / hair / outfit) gets the default model for its outfit / body (default_model()).
##
## Scene tree of one character:  <this> / Armature (Node3D, scaled by VISUAL_SCALE) / Skeleton3D / meshes

signal appearance_changed(appearance: Dictionary)

const MODEL_PATH := "res://gta/generated/models/characters/humanoid.glb"
const MODEL_DIR := "res://gta/generated/models/characters/"
const HEIGHT := 1.80
## Uniform scale of every character visual (the Player capsule r 0.35 / h 1.8 and the speeds are NOT
## scaled). Chosen against the Rodin car cabins (docs/CHARACTERS.md, "Hyper3D" section).
const VISUAL_SCALE := 0.9
## Blender actions of this rig are named "Humanoid_<Clip>"; the game sees them as "<Clip>".
const CLIP_PREFIX := "Humanoid_"

## The Rodin characters (model ids = GLB file names).
const MODELS: PackedStringArray = ["player_m", "businessman", "athlete_f", "firefighter", "gangster",
	"pedestrian_f", "punk", "police_officer"]
const MODEL_BODY := {"player_m": "m", "businessman": "m", "athlete_f": "f", "firefighter": "m", "gangster": "m",
	"pedestrian_f": "f", "punk": "m", "police_officer": "m"}
const MODEL_NAMES := {"player_m": "Track Jacket", "businessman": "Business Suit", "athlete_f": "Athletic",
	"firefighter": "Firefighter", "gangster": "Street", "pedestrian_f": "Casual", "punk": "Punk",
	"police_officer": "Police Uniform"}
## Models that are uniforms (not sold in the clothing store).
const UNIFORM_MODELS: PackedStringArray = ["firefighter", "police_officer"]
const DEFAULT_MODEL := "player_m"
## Meshes of a model GLB: whole body without the head, the head (first-person hiding), far LOD.
const MESH_BODY := "Body"
const MESH_HEAD := "Body_Head"
const MESH_LOD := "Body_LOD1"

const ARCHETYPES: PackedStringArray = [
	"player_default", "civilian_m", "civilian_f", "police", "tactical", "medic", "firefighter",
	"staff", "gang", "business", "beach",
]

## Appearance dictionary (all keys optional in apply_appearance). Only "model" changes the look now;
## the other keys are kept for save / API compatibility (and pick the default model when "model" is "").
const DEFAULT_APPEARANCE := {
	"model": "",
	"body": "m", "skin": "#dda77b", "hair": "short", "hair_color": "#3a2a1e", "beard": "",
	"top": "tee", "top_color": "#3f7fc8", "top_accent_color": "", "bottom": "jeans", "bottom_color": "#3f5f8f",
	"shoes": "sneakers", "shoes_color": "#2a2a2e", "hat": "", "hat_color": "#c8443a", "glasses": "",
	"outfit": "", "eye_color": "#2a1c14", "gloves": "",
}
const OUTFITS := {
	"police": {"hat": "police", "shoes": "boots", "shoes_color": "#1c1e23", "glasses": ""},
	"tactical": {"hat": "helmet", "glasses": "goggles", "shoes": "boots", "shoes_color": "#1c1e23", "gloves": "#202328", "beard": ""},
	"medic": {"hat": "", "shoes": "sneakers", "shoes_color": "#e9e7e1", "gloves": "#8fcae8", "glasses": ""},
	"firefighter": {"hat": "firehelmet", "shoes": "boots", "shoes_color": "#1c1e23", "gloves": "#4a3426", "glasses": ""},
	"staff": {"hat": "", "shoes": "sneakers", "shoes_color": "#2a2a2e"},
}
const UNIFORM_ONLY := {"hat": ["police", "helmet", "firehelmet"], "glasses": ["goggles"]}

const SKIN_TONES: PackedStringArray = ["#f2c9a5", "#e8b88f", "#dda77b", "#c98f63", "#b97c54", "#8a5636", "#5e3a26"]
const HAIR_COLORS: PackedStringArray = ["#22201f", "#3a2a1e", "#5a3a25", "#8a5a34", "#d9b56a", "#a6452a", "#9a9a98", "#e6e2d8"]
const HAIR_COLORS_FUN: PackedStringArray = ["#22a7a0", "#b7a6e0", "#e89aae", "#2c6fd9"]
const TOP_COLORS: PackedStringArray = [
	"#efede6", "#c8443a", "#3f7fc8", "#4e9a63", "#e8c24a", "#ee7e64", "#22a7a0", "#27405f", "#3b404b",
	"#b7a6e0", "#e89aae", "#f0802f", "#8a9a5b", "#7a50d0", "#8fcae8", "#1c1e23", "#a2d9c2", "#b35a42",
]
const BOTTOM_COLORS: PackedStringArray = [
	"#3f5f8f", "#27405f", "#1c1e23", "#bfa77a", "#3b404b", "#8d887f", "#5f6b45", "#7b5637", "#efede6", "#6b88b5",
]
const SHOE_COLORS: PackedStringArray = ["#2a2a2e", "#e9e7e1", "#4a3426", "#c8443a", "#27405f", "#1c1e23", "#7a5a3c", "#22a7a0"]
const HAT_COLORS: PackedStringArray = ["#c8443a", "#27405f", "#1c1e23", "#efede6", "#22a7a0", "#e2b13c", "#4e9a63", "#3b404b", "#ee7e64", "#bfa77a"]
const SUIT_COLORS: PackedStringArray = ["#27405f", "#3b404b", "#1c1e23", "#5b6470", "#7b5637", "#8d887f"]
const EYE_COLORS: PackedStringArray = ["#2a1c14", "#3b2a1c", "#2e4a63", "#3d5a3a", "#1c1e23"]
const GANG_COLORS: PackedStringArray = ["#7a50d0", "#2f9e5c"]

const _CONTRACT_BONES: PackedStringArray = [
	"Root", "Hips", "Spine", "Chest", "Neck", "Head",
	"Shoulder_L", "UpperArm_L", "LowerArm_L", "Hand_L", "Shoulder_R", "UpperArm_R", "LowerArm_R", "Hand_R",
	"UpperLeg_L", "LowerLeg_L", "Foot_L", "UpperLeg_R", "LowerLeg_R", "Foot_R",
]

@export var appearance: Dictionary = {}
@export var default_archetype: String = "player_default"

# --- shared library -----------------------------------------------------------------------------
static var _lib_state: int = 0                 # 0 not built, 1 ok, -1 failed
static var _bones: Array = []                  # [{"name", "parent", "rest"}]
static var _skel_xform: Transform3D = Transform3D.IDENTITY
static var _anims: Dictionary = {}             # clip name -> Animation
static var _models: Dictionary = {}            # model id -> {mesh name -> {"mesh": Mesh, "skin": Skin}} ({} = missing)

var _skeleton: Skeleton3D = null
var _armature: Node3D = null
var _parts: Dictionary = {}                    # mesh name -> MeshInstance3D
var _current: Dictionary = {}
var _attachments: Dictionary = {}
var _lod: int = 0
var _head_visible: bool = true
var _applied: bool = false
var _anim_player: AnimationPlayer = null


func _ready() -> void:
	_build()
	if _applied:
		return
	if not appearance.is_empty():
		apply_appearance(appearance)
	elif default_archetype != "":
		_apply_default_look.call_deferred()


func _apply_default_look() -> void:
	if not _applied and default_archetype != "":
		randomize_appearance(default_archetype, 0)


# =================================================================================================
# public API
# =================================================================================================

func get_skeleton() -> Skeleton3D:
	_build()
	return _skeleton


func apply_appearance(a: Dictionary) -> void:
	_build()
	_current = normalize_appearance(a)
	appearance = _current.duplicate()
	_applied = true
	if _skeleton == null:
		return
	_rebuild_parts()
	appearance_changed.emit(get_appearance())


func update_appearance(partial: Dictionary) -> void:
	var a := get_appearance()
	for k: Variant in partial.keys():
		a[k] = partial[k]
	if not partial.has("model") and (partial.has("outfit") or partial.has("top") or partial.has("body")):
		a["model"] = ""                    # an old-style garment change picks the default model again
	apply_appearance(a)


func get_appearance() -> Dictionary:
	if _current.is_empty():
		return normalize_appearance(appearance)
	return _current.duplicate()


func randomize_appearance(archetype: String, rng_seed: int = 0) -> void:
	apply_appearance(make_appearance(archetype, rng_seed))


func get_bone_attachment(bone: String) -> Node3D:
	_build()
	if _skeleton == null:
		return null
	var existing: Variant = _attachments.get(bone, null)
	if existing != null and is_instance_valid(existing):
		return existing as Node3D
	var idx := _skeleton.find_bone(bone)
	if idx < 0:
		push_warning("CharacterVisual: unknown bone '%s'" % bone)
		return null
	var att := BoneAttachment3D.new()
	att.name = "Attach_" + bone
	_skeleton.add_child(att)
	att.bone_name = bone
	att.bone_idx = idx
	_attachments[bone] = att
	return att


## 0 = full model (Body + Body_Head), 1 = Body_LOD1 (25 % triangles) with shadows, 2 = LOD1, no shadows.
func set_lod(level: int) -> void:
	_lod = clampi(level, 0, 2)
	_refresh_visibility()


## slot -> ids for wardrobe / shop UIs. The Rodin looks are whole models: only "model" (and "body") have
## options; the old garment / hair slots are listed empty so UIs built on them show nothing to buy.
func get_part_options(include_uniform_parts: bool = false) -> Dictionary:
	var models: Array = []
	for m: String in MODELS:
		if include_uniform_parts or not UNIFORM_MODELS.has(m):
			models.append(m)
	return {"body": ["m", "f"], "model": models, "hair": ["bald"], "beard": [""], "top": [], "bottom": [],
		"shoes": [], "hat": [""], "glasses": [""], "outfit": [""], "skin": [], "hair_color": [], "top_color": [],
		"bottom_color": [], "shoes_color": [], "hat_color": []}


# =================================================================================================
# extras
# =================================================================================================

## First-person camera: the head mesh only casts shadows.
func set_head_visible(on: bool) -> void:
	_head_visible = on
	_refresh_visibility()


func get_grip_transform(bone: String = "Hand_R") -> Transform3D:
	_build()
	if _skeleton == null:
		return Transform3D.IDENTITY
	var bi := _skeleton.find_bone(bone)
	if bi < 0:
		return Transform3D.IDENTITY
	var rest := _skeleton.get_bone_global_rest(bi)
	var side := -1.0 if bone.ends_with("_L") else 1.0
	var w := Basis(Vector3(0.0, side, 0.0), Vector3(0.0, 0.0, -1.0), Vector3(-side, 0.0, 0.0))
	return rest.affine_inverse() * Transform3D(w, rest.origin + Vector3(0.075 * side, -0.03, 0.0))


func get_active_parts() -> PackedStringArray:
	var out: PackedStringArray = []
	for k: String in _parts.keys():
		out.append(k)
	out.sort()
	return out


func get_part_node(part_name: String) -> MeshInstance3D:
	return _parts.get(part_name, null) as MeshInstance3D


## The Rodin model id this character shows.
func get_model_id() -> String:
	return str(_current.get("model", DEFAULT_MODEL))


func set_static_pose(pose: String = "relaxed") -> void:
	_build()
	if _skeleton == null:
		return
	_skeleton.reset_bone_poses()
	if pose == "relaxed":
		pose_bone_model("UpperArm_R", Basis(Vector3.BACK, deg_to_rad(-76.0)))
		pose_bone_model("UpperArm_L", Basis(Vector3.BACK, deg_to_rad(76.0)))
		pose_bone_model("LowerArm_R", Basis(Vector3.UP, deg_to_rad(14.0)))
		pose_bone_model("LowerArm_L", Basis(Vector3.UP, deg_to_rad(-14.0)))


func pose_bone_model(bone: String, rot: Basis) -> void:
	if _skeleton == null:
		return
	var i := _skeleton.find_bone(bone)
	if i < 0:
		return
	var parent := _skeleton.get_bone_parent(i)
	var pr := Basis.IDENTITY
	if parent >= 0:
		pr = _skeleton.get_bone_global_rest(parent).basis
	var local := pr.inverse() * rot * pr * _skeleton.get_bone_rest(i).basis
	_skeleton.set_bone_pose_rotation(i, local.get_rotation_quaternion())


static func get_clip_names() -> PackedStringArray:
	_ensure_library()
	var out: PackedStringArray = []
	for k: String in _anims.keys():
		out.append(k)
	out.sort()
	return out


func get_animation_player() -> AnimationPlayer:
	_build()
	if _skeleton == null or _anims.is_empty():
		return null
	if _anim_player != null and is_instance_valid(_anim_player):
		return _anim_player
	_anim_player = AnimationPlayer.new()
	_anim_player.name = "ClipPlayer"
	add_child(_anim_player)
	_anim_player.root_node = _anim_player.get_path_to(self)
	var lib := AnimationLibrary.new()
	for k: String in _anims.keys():
		lib.add_animation(k, _anims[k])
	_anim_player.add_animation_library("", lib)
	return _anim_player


static func to_color(v: Variant, fallback: Color = Color.MAGENTA) -> Color:
	if v is Color:
		return v
	if v is String or v is StringName:
		var s := str(v)
		if s != "" and Color.html_is_valid(s):
			return Color.html(s)
	return fallback


static func color_to_str(c: Color) -> String:
	return "#" + c.to_html(false)


## Default model of an appearance without a valid "model" (old saves / garment-only callers).
static func default_model(a: Dictionary) -> String:
	var outfit := str(a.get("outfit", "")).to_lower()
	var female := str(a.get("body", "m")) == "f"
	match outfit:
		"police", "tactical":
			return "police_officer"
		"firefighter":
			return "firefighter"
		"medic", "staff":
			return "pedestrian_f" if female else DEFAULT_MODEL
	if str(a.get("top", "")).to_lower() == "suit" and not female:
		return "businessman"
	return "pedestrian_f" if female else DEFAULT_MODEL


## Fills in defaults, converts colours to "#rrggbb" and resolves "model" (body follows the model).
static func normalize_appearance(a: Dictionary) -> Dictionary:
	var out: Dictionary = DEFAULT_APPEARANCE.duplicate()
	var outfit := str(a.get("outfit", "")).to_lower()
	if outfit != "" and OUTFITS.has(outfit):
		var od: Dictionary = OUTFITS[outfit]
		for k: String in od.keys():
			out[k] = od[k]
	for k: Variant in a.keys():
		var key := str(k)
		var v: Variant = a[k]
		if v == null:
			continue
		if key.ends_with("_color") or key == "skin" or key == "gloves":
			if v is Color:
				out[key] = color_to_str(v)
			else:
				var s := str(v)
				if s == "" or Color.html_is_valid(s):
					out[key] = ("#" + Color.html(s).to_html(false)) if s != "" else ""
		else:
			out[key] = str(v).to_lower()
	if str(out["body"]) != "f":
		out["body"] = "m"
	if str(out["hair"]) == "":
		out["hair"] = "bald"
	if str(out["skin"]) == "":
		out["skin"] = DEFAULT_APPEARANCE["skin"]
	var model := str(out.get("model", ""))
	if not MODELS.has(model):
		model = default_model(out)
	out["model"] = model
	out["body"] = MODEL_BODY.get(model, out["body"])
	return out


## Deterministic look for an archetype: the Rodin model (archetype -> model table, by seed) plus the
## legacy keys of the procedural generator (kept so callers / saves that read them keep working).
static func make_appearance(archetype: String, rng_seed: int = 0) -> Dictionary:
	var rng := RandomNumberGenerator.new()
	rng.seed = hash(rng_seed) ^ 0x5bd1e995
	var raw := archetype.to_lower()
	var arch := resolve_archetype(raw)
	if arch == "civilian":
		arch = "civilian_m" if rng.randf() < 0.5 else "civilian_f"
	var pick := RandomNumberGenerator.new()
	pick.seed = hash(rng_seed) ^ 0x2c1b3c6d
	var female := rng.randf() < 0.42
	var model := DEFAULT_MODEL
	match arch:
		"player_default":
			model = "player_m"
		"civilian_m":
			model = "businessman" if pick.randf() < 0.5 else "player_m"
		"civilian_f":
			model = "pedestrian_f" if pick.randf() < 0.5 else "athlete_f"
		"police", "tactical":
			model = "police_officer"
		"firefighter":
			model = "firefighter"
		"gang":
			model = "gangster" if pick.randf() < 0.5 else "punk"
		"business":
			model = "businessman"
		"beach":
			model = "athlete_f" if female else "player_m"
		"medic", "staff":
			model = "pedestrian_f" if female else "player_m"
	var a: Dictionary = {"model": model, "skin": _pick(rng, SKIN_TONES), "hair_color": _pick(rng, HAIR_COLORS),
		"eye_color": _pick(rng, EYE_COLORS)}
	match arch:
		"police":
			a["outfit"] = "police"
		"tactical":
			a["outfit"] = "tactical"
		"medic":
			a["outfit"] = "medic"
		"firefighter":
			a["outfit"] = "firefighter"
		"staff":
			a["outfit"] = "staff"
		"business":
			a["top"] = "suit"
			a["bottom"] = "slacks"
			a["shoes"] = "dress"
		"gang":
			a["top"] = "vest"
			a["hat"] = "bandana" if model == "gangster" else ""
		"player_default":
			a.merge({"skin": "#dda77b", "hair": "short", "hair_color": "#3a2a1e", "top": "jacket",
				"top_color": "#22a7a0", "bottom": "jeans", "bottom_color": "#27405f", "shoes": "sneakers",
				"shoes_color": "#e9e7e1"}, true)
	return normalize_appearance(a)


static func resolve_archetype(archetype: String) -> String:
	var a := archetype.to_lower()
	if ARCHETYPES.has(a):
		return a
	if a == "player":
		return "player_default"
	for rule: Array in [
			[["swat", "tactical", "armed", "soldier", "riot"], "tactical"],
			[["police", "cop", "officer", "sheriff", "patrol"], "police"],
			[["medic", "doctor", "nurse", "ambulance"], "medic"],
			[["fire"], "firefighter"],
			[["staff", "shop", "clerk", "vendor", "cashier", "keeper", "mechanic", "barber", "waiter", "bartender"], "staff"],
			[["gang", "thug", "criminal", "dealer", "hostile"], "gang"],
			[["business", "office", "suit", "banker"], "business"],
			[["beach", "tourist", "surfer", "swim"], "beach"],
			[["female", "woman", "_f"], "civilian_f"],
			[["male", "man", "_m"], "civilian_m"]]:
		for key: String in rule[0]:
			if key.begins_with("_"):
				if a.ends_with(key):
					return str(rule[1])
			elif a.contains(key):
				return str(rule[1])
	return "civilian"


# =================================================================================================
# internals
# =================================================================================================

static func _pick(rng: RandomNumberGenerator, list: Variant) -> String:
	var n: int = list.size()
	return str(list[rng.randi() % n])


static func _ensure_library() -> bool:
	if _lib_state == 1:
		return true
	if _lib_state == -1:
		return false
	_lib_state = -1
	if not ResourceLoader.exists(MODEL_PATH):
		push_error("CharacterVisual: character model missing: " + MODEL_PATH)
		return false
	var ps := load(MODEL_PATH) as PackedScene
	if ps == null:
		push_error("CharacterVisual: could not load " + MODEL_PATH)
		return false
	var inst := ps.instantiate()
	var skel := _find_skeleton_in(inst)
	if skel == null:
		push_error("CharacterVisual: no Skeleton3D in " + MODEL_PATH)
		inst.free()
		return false
	_bones.clear()
	for i in skel.get_bone_count():
		_bones.append({"name": skel.get_bone_name(i), "parent": skel.get_bone_parent(i), "rest": skel.get_bone_rest(i)})
	for b: String in _CONTRACT_BONES:
		if skel.find_bone(b) < 0:
			push_error("CharacterVisual: contract bone '%s' missing in %s" % [b, MODEL_PATH])
	var xf := Transform3D.IDENTITY
	var n: Node = skel
	while n != null and n != inst:
		if n is Node3D:
			xf = (n as Node3D).transform * xf
		n = n.get_parent()
	_skel_xform = xf
	# humanoid.glb carries the default model too: register it without a second load
	_models[DEFAULT_MODEL] = _meshes_of(inst)
	var players: Array[Node] = inst.find_children("*", "AnimationPlayer", true, false)
	for pn: Node in players:
		var ap := pn as AnimationPlayer
		for anim_name: StringName in ap.get_animation_list():
			var src := ap.get_animation(anim_name)
			if src == null:
				continue
			var anim := src.duplicate() as Animation
			for t in anim.get_track_count():
				var path := anim.track_get_path(t)
				if path.get_subname_count() > 0:
					anim.track_set_path(t, NodePath("Armature/Skeleton3D:" + path.get_concatenated_subnames()))
			var clean := String(anim_name)
			if clean.contains("/"):
				clean = clean.get_slice("/", clean.get_slice_count("/") - 1)
			if not clean.begins_with(CLIP_PREFIX):
				continue
			clean = clean.trim_prefix(CLIP_PREFIX)
			anim.loop_mode = Animation.LOOP_LINEAR
			_anims[clean] = anim
	inst.free()
	_lib_state = 1
	return true


static func _meshes_of(inst: Node) -> Dictionary:
	var out: Dictionary = {}
	for node: Node in inst.find_children("*", "MeshInstance3D", true, false):
		var mi := node as MeshInstance3D
		if mi.mesh != null:
			out[String(mi.name)] = {"mesh": mi.mesh, "skin": mi.skin}
	return out


## Meshes of a model ({} when its GLB is missing - callers fall back to the default model).
static func _model_meshes(model: String) -> Dictionary:
	if not _ensure_library():
		return {}
	if _models.has(model):
		return _models[model]
	var path := MODEL_DIR + model + ".glb"
	var entry: Dictionary = {}
	if ResourceLoader.exists(path):
		var ps := load(path) as PackedScene
		if ps != null:
			var inst := ps.instantiate()
			entry = _meshes_of(inst)
			inst.free()
	if entry.is_empty():
		push_warning("CharacterVisual: model '%s' missing (%s) - using %s" % [model, path, DEFAULT_MODEL])
	_models[model] = entry
	return entry


static func _find_skeleton_in(node: Node) -> Skeleton3D:
	if node is Skeleton3D:
		return node as Skeleton3D
	for c in node.get_children():
		var s := _find_skeleton_in(c)
		if s != null:
			return s
	return null


func _build() -> void:
	if _skeleton != null:
		return
	var existing := get_node_or_null("Armature/Skeleton3D") as Skeleton3D
	if existing != null:
		_armature = get_node("Armature") as Node3D
		_skeleton = existing
		_ensure_library()
		for c in _skeleton.get_children():
			if c is MeshInstance3D:
				_parts[String(c.name)] = c
			elif c is BoneAttachment3D:
				_attachments[String((c as BoneAttachment3D).bone_name)] = c
		return
	if not _ensure_library():
		return
	_armature = Node3D.new()
	_armature.name = "Armature"
	add_child(_armature)
	_armature.scale = Vector3.ONE * VISUAL_SCALE
	_skeleton = Skeleton3D.new()
	_skeleton.name = "Skeleton3D"
	_armature.add_child(_skeleton)
	_skeleton.transform = _skel_xform
	for b: Dictionary in _bones:
		_skeleton.add_bone(str(b["name"]))
	for i in _bones.size():
		var b: Dictionary = _bones[i]
		_skeleton.set_bone_parent(i, int(b["parent"]))
		_skeleton.set_bone_rest(i, b["rest"])
	_skeleton.reset_bone_poses()


func _rebuild_parts() -> void:
	var model := str(_current.get("model", DEFAULT_MODEL))
	var meshes := _model_meshes(model)
	if meshes.is_empty():
		model = DEFAULT_MODEL
		meshes = _model_meshes(model)
	var same := str(get_meta("model", "")) == model
	if not same:
		for part_name: String in _parts.keys():
			var old: MeshInstance3D = _parts[part_name]
			if is_instance_valid(old):
				if old.get_parent() != null:
					old.get_parent().remove_child(old)
				old.queue_free()
		_parts.clear()
		for mesh_name: String in [MESH_BODY, MESH_HEAD, MESH_LOD]:
			if not meshes.has(mesh_name):
				continue
			var e: Dictionary = meshes[mesh_name]
			var mi := MeshInstance3D.new()
			mi.name = mesh_name
			mi.mesh = e["mesh"]
			mi.skin = e["skin"]
			_skeleton.add_child(mi)
			mi.skeleton = NodePath("..")
			_parts[mesh_name] = mi
		set_meta("model", model)
	_refresh_visibility()


func _refresh_visibility() -> void:
	var has_lod := _parts.has(MESH_LOD)
	var far := _lod >= 1 and has_lod
	for part_name: String in _parts.keys():
		var mi: MeshInstance3D = _parts[part_name]
		if not is_instance_valid(mi):
			continue
		var is_lod := part_name == MESH_LOD
		mi.visible = is_lod == far
		var shadow := GeometryInstance3D.SHADOW_CASTING_SETTING_ON
		if _lod >= 2:
			shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		if part_name == MESH_HEAD and not _head_visible and not far:
			shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_SHADOWS_ONLY
		mi.cast_shadow = shadow
