extends Node
## CHARACTER module test (Hyper3D experiment): the eight Rodin character models on the shared 20-bone
## skeleton - every archetype, every model, the CharacterVisual API (incl. old saves with garment keys),
## LOD, ragdoll duplicate, Blender clips and weapons in the right hand.
##
##   tools\godot.ps1 -Mode headless -Frames 600 -UserArgs '--test=chr_lineup','--no_player','--disable=world,traffic,peds,police'
##   tools\godot.ps1 -Mode window   -Frames 240 -UserArgs '--test=chr_lineup','--no_player','--disable=world,traffic,peds,police'
##
## The windowed run saves qa/screenshots/chr_lineup.png (+ _close, _close2, _back, _poses, _clips,
## _models, _models_back, _faces, _faces2, _grip).
## The stage (floor, backdrop, lights, camera) is test scaffolding, not game content.

const SCENE := "res://gta/scenes/characters/humanoid.tscn"
const ORIGIN := Vector3(0.0, 300.0, 0.0)
const LINEUP := [
	["player_default", 0], ["civilian_m", 11], ["civilian_f", 7], ["police", 3], ["tactical", 5], ["medic", 2],
	["firefighter", 4], ["staff", 9], ["gang", 6], ["business", 8], ["beach", 12], ["civilian_f", 21],
]
const BONES := ["Root", "Hips", "Spine", "Chest", "Neck", "Head",
	"Shoulder_L", "UpperArm_L", "LowerArm_L", "Hand_L", "Shoulder_R", "UpperArm_R", "LowerArm_R", "Hand_R",
	"UpperLeg_L", "LowerLeg_L", "Foot_L", "UpperLeg_R", "LowerLeg_R", "Foot_R"]

# hand-made poses (model axes: X right, F forward, U up; degrees), applied in order
const POSES := {
	"walk": {"UpperArm_R": [["F", 76], ["X", 28]], "UpperArm_L": [["F", -76], ["X", -28]],
		"LowerArm_R": [["U", 20]], "LowerArm_L": [["U", -38]],
		"UpperLeg_R": [["X", -24]], "LowerLeg_R": [["X", -30]], "UpperLeg_L": [["X", 30]], "LowerLeg_L": [["X", -12]],
		"Foot_L": [["X", 10]], "Foot_R": [["X", -20]], "Spine": [["X", 4]]},
	"seated": {"UpperLeg_R": [["X", 88]], "UpperLeg_L": [["X", 88]], "LowerLeg_R": [["X", -86]], "LowerLeg_L": [["X", -86]],
		"UpperArm_R": [["F", 50], ["U", 40]], "UpperArm_L": [["F", -50], ["U", -40]],
		"LowerArm_R": [["U", 45]], "LowerArm_L": [["U", -45]], "Spine": [["X", -4]]},
	"aim": {"UpperArm_R": [["U", 82], ["F", 4]], "UpperArm_L": [["U", -62], ["F", -6]],
		"LowerArm_R": [["U", 8]], "LowerArm_L": [["U", -48]], "Head": [["X", 3]], "Chest": [["U", -8]]},
	"crouch": {"UpperLeg_R": [["X", 70]], "UpperLeg_L": [["X", 40]], "LowerLeg_R": [["X", -110]], "LowerLeg_L": [["X", -100]],
		"Spine": [["X", 18]], "UpperArm_R": [["F", 70]], "UpperArm_L": [["F", -70]]},
}

# every Rodin model, in the order of CharacterVisual.MODELS (second little stage, 40 m to the side)
const MODELS := ["player_m", "businessman", "athlete_f", "firefighter", "gangster", "pedestrian_f", "punk", "police_officer"]
const ARCH_MODELS := {"player_default": ["player_m"], "civilian_m": ["businessman", "player_m"],
	"civilian_f": ["pedestrian_f", "athlete_f"], "police": ["police_officer"], "tactical": ["police_officer"],
	"firefighter": ["firefighter"], "gang": ["gangster", "punk"], "business": ["businessman"],
	"beach": ["athlete_f", "player_m"], "medic": ["pedestrian_f", "player_m"], "staff": ["pedestrian_f", "player_m"]}
const PARTS := ["Body", "Body_Head", "Body_LOD1"]
const MAX_TRIS := 12000
const VARIETY_X := 40.0
const WEAPON_DIR := "res://gta/generated/models/weapons/"
const ANIMATOR_SCRIPT := "res://gta/code/characters/humanoid_animator.gd"

var _stage: Node3D
var _models: Array[Node3D] = []
var _vwalls: Array[Node3D] = []
var _grip: Array[Node3D] = []
var _cam: Camera3D
var _wall: MeshInstance3D
var _sun: DirectionalLight3D
var _chars: Array[Node3D] = []
var _extras: Array[Node3D] = []
var _clip_chars: Array[Node3D] = []


func _ready() -> void:
	var t := TestHarness
	await t.wait_frames(4)
	if not t.check(ResourceLoader.exists(SCENE), "humanoid.tscn exists"):
		t.finish(false, "humanoid scene missing")
		return
	var ps := load(SCENE) as PackedScene
	if not t.check(ps != null, "humanoid.tscn loads"):
		t.finish(false, "humanoid scene does not load")
		return
	_build_stage()

	# --- spawn the line-up (archetypes) --------------------------------------------------------
	var t0 := Time.get_ticks_usec()
	for i in LINEUP.size():
		var arch: String = LINEUP[i][0]
		var v := ps.instantiate() as Node3D
		v.name = "Char_%02d_%s" % [i, arch]
		_stage.add_child(v)
		var row := i / 6
		var colm := i % 6
		v.position = Vector3((colm - 2.5) * 0.98 + (0.3 if row == 1 else 0.0), 0.55 * row, 1.55 * row)
		v.call("randomize_appearance", arch, int(LINEUP[i][1]))
		v.call("set_static_pose", "relaxed")
		_chars.append(v)
	var spawn_ms := float(Time.get_ticks_usec() - t0) / 1000.0
	t.log_line("spawned %d characters in %.2f ms (the first one of each model loads its GLB)" % [_chars.size(), spawn_ms])
	await t.wait_frames(3)

	# --- per character checks -----------------------------------------------------------------
	var seen: Dictionary = {}
	for i in _chars.size():
		var v := _chars[i]
		var arch: String = LINEUP[i][0]
		var skel := v.call("get_skeleton") as Skeleton3D
		t.check(_contract_skeleton(skel), "%s: skeleton has the 20 contract bones in order" % v.name)
		if skel == null:
			continue
		var parts: PackedStringArray = v.call("get_active_parts")
		t.check(parts == PackedStringArray(PARTS), "%s: meshes %s" % [v.name, str(parts)])
		t.check(_skinned(v), "%s: every mesh is skinned to the character's skeleton" % v.name)
		var model := str(v.call("get_model_id"))
		seen[model] = true
		var allowed: Array = ARCH_MODELS.get(arch, [])
		t.check(allowed.has(model), "%s: archetype %s -> model %s (allowed %s)" % [v.name, arch, model, str(allowed)])
		var app: Dictionary = v.call("get_appearance")
		var want_body := "f" if model in ["athlete_f", "pedestrian_f"] else "m"
		t.check(str(app.get("body", "")) == want_body and str(app.get("model", "")) == model,
				"%s: appearance model %s, body %s follows the model" % [v.name, str(app.get("model")), str(app.get("body"))])
		var b := v.call("get_part_node", "Body") as MeshInstance3D
		var lod := v.call("get_part_node", "Body_LOD1") as MeshInstance3D
		t.check(b != null and b.visible and lod != null and not lod.visible, "%s: LOD0 shows Body + Body_Head, LOD1 hidden" % v.name)
	t.log_line("models in the archetype line-up: " + str(seen.keys()))
	t.check(seen.size() >= 6, "the archetype line-up shows %d different models" % seen.size())

	# --- API checks on one extra character ---------------------------------------------------
	var probe := ps.instantiate() as Node3D
	probe.name = "Probe"
	_stage.add_child(probe)
	probe.position = Vector3(0.0, 0.0, 6.0)
	var a1: Dictionary = CharacterVisual.make_appearance("civilian_m", 5)
	var a2: Dictionary = CharacterVisual.make_appearance("civilian_m", 5)
	var a3: Dictionary = CharacterVisual.make_appearance("civilian_m", 6)
	t.check(a1 == a2, "make_appearance is deterministic for the same seed")
	t.check(a1 != a3, "different seeds give different looks")
	var by_seed: Dictionary = {}
	for sd in 40:
		by_seed[str(CharacterVisual.make_appearance("gang", sd).get("model"))] = true
	t.check(by_seed.has("gangster") and by_seed.has("punk") and by_seed.size() == 2, "gang picks gangster or punk by seed " + str(by_seed.keys()))
	var alias_ok := true
	for pair: Array in [["swat", "tactical"], ["police_officer", "police"], ["shopkeeper", "staff"], ["gang_b", "gang"],
			["paramedic", "medic"], ["fireman", "firefighter"], ["office_worker", "business"], ["civilian_female", "civilian_f"],
			["taxi_driver", "civilian"], ["player", "player_default"], ["tactical", "tactical"]]:
		if CharacterVisual.resolve_archetype(pair[0]) != pair[1]:
			alias_ok = false
			t.log_line("archetype alias %s -> %s (expected %s)" % [pair[0], CharacterVisual.resolve_archetype(pair[0]), pair[1]])
	t.check(alias_ok, "foreign archetype ids map onto the visual archetypes")
	t.check(str(CharacterVisual.make_appearance("swat", 1).get("model", "")) == "police_officer"
			and MODELS.has(str(CharacterVisual.make_appearance("some_unknown_id", 1).get("model", "x"))), "aliases and unknown ids produce valid looks")
	# an OLD save: garment keys, no "model" -> the default model for that body, no crash
	probe.call("apply_appearance", {"body": "f", "hair": "long", "top": "hoodie", "top_color": Color(0.9, 0.2, 0.2),
		"bottom": "skirt", "shoes": "boots", "hat": "beanie", "glasses": "round"})
	t.check(str(probe.call("get_model_id")) == "pedestrian_f" and (probe.call("get_active_parts") as PackedStringArray).size() == 3,
			"old save (body f + garments, no model) -> pedestrian_f")
	var got: Dictionary = probe.call("get_appearance")
	t.check(str(got.get("top_color", "")) == "#e63333" and str(got.get("top", "")) == "hoodie",
			"legacy keys survive get_appearance (top %s, colour %s)" % [str(got.get("top", "")), str(got.get("top_color", ""))])
	probe.call("apply_appearance", {"outfit": "police", "body": "m"})
	t.check(str(probe.call("get_model_id")) == "police_officer", "old save with outfit police -> police_officer")
	probe.call("apply_appearance", {"model": "zombie", "top": "tee"})
	t.check(str(probe.call("get_model_id")) == "player_m", "an unknown model id falls back to player_m")
	probe.call("apply_appearance", {"model": "punk"})
	var parts_a: PackedStringArray = probe.call("get_active_parts")
	got = probe.call("get_appearance")
	probe.call("apply_appearance", got)
	t.check(str(probe.call("get_model_id")) == "punk" and probe.call("get_active_parts") == parts_a,
			"apply_appearance(get_appearance()) is a no-op round trip")
	probe.call("update_appearance", {"top": "suit"})
	t.check(str(probe.call("get_model_id")) == "businessman", "update_appearance with an old garment key re-derives the model (suit -> businessman)")
	probe.call("update_appearance", {"model": "gangster"})
	t.check(str(probe.call("get_model_id")) == "gangster", "update_appearance({model}) swaps the model")
	var att := probe.call("get_bone_attachment", "Hand_R") as Node3D
	t.check(att is BoneAttachment3D and att == probe.call("get_bone_attachment", "Hand_R"), "get_bone_attachment returns a cached BoneAttachment3D")
	probe.call("update_appearance", {"model": "businessman"})
	t.check(att != null and is_instance_valid(att) and att == probe.call("get_bone_attachment", "Hand_R"), "the hand socket survives a model swap")
	var pb := probe.call("get_part_node", "Body") as MeshInstance3D
	var pl := probe.call("get_part_node", "Body_LOD1") as MeshInstance3D
	probe.call("set_lod", 1)
	t.check(pb != null and pl != null and not pb.visible and pl.visible and pl.cast_shadow == GeometryInstance3D.SHADOW_CASTING_SETTING_ON,
			"set_lod(1) shows Body_LOD1 with shadows")
	probe.call("set_lod", 2)
	t.check(pl != null and pl.visible and pl.cast_shadow == GeometryInstance3D.SHADOW_CASTING_SETTING_OFF, "set_lod(2) drops the shadows")
	probe.call("set_lod", 0)
	t.check(pb != null and pl != null and pb.visible and not pl.visible, "set_lod(0) shows the full model again")
	var opts: Dictionary = probe.call("get_part_options")
	var opts_all: Dictionary = probe.call("get_part_options", true)
	t.check((opts.get("model", []) as Array).size() == 6 and (opts_all.get("model", []) as Array).size() == 8
			and (opts.get("top", [0]) as Array).is_empty(), "get_part_options: 6 civilian looks (8 with uniforms), garments empty")
	# the same model shares its mesh resources
	var p2 := ps.instantiate() as Node3D
	_stage.add_child(p2)
	p2.position = Vector3(1.0, 0.0, 6.0)
	p2.call("apply_appearance", probe.call("get_appearance"))
	var m1 := probe.call("get_part_node", "Body") as MeshInstance3D
	var m2 := p2.call("get_part_node", "Body") as MeshInstance3D
	t.check(m1 != null and m2 != null and m1.mesh == m2.mesh, "characters of the same model share the Mesh resources")
	# duplicate() keeps working (ragdoll fallback path)
	var dup := probe.duplicate() as Node3D
	_stage.add_child(dup)
	dup.position = Vector3(2.0, 0.0, 6.0)
	await t.wait_frames(1)
	var dskel := dup.call("get_skeleton") as Skeleton3D
	t.check(dskel != null and dskel.get_bone_count() == 20 and (dup.call("get_active_parts") as PackedStringArray).size() == 3
			and str(dup.call("get_model_id")) == "businessman", "a duplicated visual adopts its copied rig")
	t.check(Registry.get_def("clothing", "look_punk") != null and Registry.get_def("clothing", "look_businessman") != null,
			"appearance registry sells the Rodin looks")
	_extras = [probe, p2, dup]
	# a visual that nobody dresses gets the default look by itself (deferred to the end of the frame)
	var lazy := ps.instantiate() as Node3D
	_stage.add_child(lazy)
	lazy.position = Vector3(3.0, 0.0, 6.0)
	_extras.append(lazy)
	t.check(lazy.call("get_skeleton") != null and (lazy.call("get_active_parts") as PackedStringArray).is_empty(),
			"an undressed visual has its skeleton immediately (meshes follow deferred)")
	await t.wait_frames(2)
	t.check(str(lazy.call("get_model_id")) == "player_m" and (lazy.call("get_active_parts") as PackedStringArray).size() == 3,
			"... and wears the default player model one frame later")

	# --- optional Blender-authored clips (Idle / Walk / Run) ------------------------------------
	var clip_names := CharacterVisual.get_clip_names()
	t.log_line("GLB clips: " + str(clip_names))
	if clip_names.size() > 0:
		t.check(clip_names.has("Idle") and clip_names.has("Walk") and clip_names.has("Run"), "the GLB carries the Idle, Walk and Run clips")
		# [archetype, seed, clip, time]
		var plan := [["civilian_m", 31, "Idle", 0.75], ["civilian_f", 32, "Walk", 0.0], ["player_default", 0, "Walk", 0.25],
			["business", 33, "Walk", 0.5], ["police", 34, "Run", 0.1667], ["beach", 35, "Run", 0.5]]
		for i in plan.size():
			var cv := ps.instantiate() as Node3D
			cv.name = "Clip_%d_%s" % [i, plan[i][2]]
			_stage.add_child(cv)
			cv.position = Vector3((i - 2.5) * 1.25, 0.0, 7.5)
			cv.rotation.y = -PI * 0.5            # face +X: the camera sees the gait from the side
			cv.call("randomize_appearance", plan[i][0], plan[i][1])
			var apl := cv.call("get_animation_player") as AnimationPlayer
			if not t.check(apl != null and apl.has_animation(plan[i][2]), "%s: clip '%s' is available through get_animation_player()" % [cv.name, plan[i][2]]):
				continue
			apl.play(plan[i][2])
			apl.seek(float(plan[i][3]), true)
			apl.pause()
			_clip_chars.append(cv)
		await t.wait_frames(2)
		if _clip_chars.size() == plan.size():
			var walk_a := _clip_chars[2].call("get_skeleton") as Skeleton3D      # Walk @ 0.25 s: right leg forward
			var walk_b := _clip_chars[3].call("get_skeleton") as Skeleton3D      # Walk @ 0.50 s: legs passing
			var leg := walk_a.find_bone("UpperLeg_R")
			var qa := walk_a.get_bone_pose_rotation(leg)
			var qb := walk_b.get_bone_pose_rotation(leg)
			var rest_q := walk_a.get_bone_rest(leg).basis.get_rotation_quaternion()
			t.check(rad_to_deg(qa.angle_to(rest_q)) > 15.0 and rad_to_deg(qa.angle_to(qb)) > 15.0,
					"Walk clip moves the legs (UpperLeg_R %.1f deg from rest at 0.25 s, %.1f deg between 0.25 s and 0.5 s)" % [rad_to_deg(qa.angle_to(rest_q)), rad_to_deg(qa.angle_to(qb))])
			var foot_y := walk_a.global_transform * walk_a.get_bone_global_pose(walk_a.find_bone("Foot_R")).origin
			var hips_y := walk_a.get_bone_pose_position(walk_a.find_bone("Hips")).y
			t.check(hips_y > 0.80 and hips_y < 0.96, "Walk clip keeps the hips at a sane height (%.3f m)" % hips_y)
			t.check(foot_y.y - _stage.global_position.y > -0.02, "Walk clip keeps the feet above the ground (ankle %.3f m)" % (foot_y.y - _stage.global_position.y))
			var apl2 := _clip_chars[2].call("get_animation_player") as AnimationPlayer
			var walk_anim := apl2.get_animation("Walk")
			t.check(absf(walk_anim.length - 1.0) < 0.05 and walk_anim.loop_mode == Animation.LOOP_LINEAR, "Walk is a 1.0 s loop (length %.3f)" % walk_anim.length)

	# --- every model: budget, size, skin ----------------------------------------------------------
	_build_variety_stage()
	for i in MODELS.size():
		var mv := ps.instantiate() as Node3D
		mv.name = "Model_%s" % MODELS[i]
		_stage.add_child(mv)
		mv.position = Vector3(VARIETY_X + (i - 3.5) * 0.9, 0.0, 0.0)
		mv.call("apply_appearance", {"model": MODELS[i]})
		mv.call("set_static_pose", "relaxed")
		_models.append(mv)
		var ok_model: bool = str(mv.call("get_model_id")) == str(MODELS[i])
		var body := mv.call("get_part_node", "Body") as MeshInstance3D
		var headm := mv.call("get_part_node", "Body_Head") as MeshInstance3D
		var lodm := mv.call("get_part_node", "Body_LOD1") as MeshInstance3D
		if not t.check(ok_model and body != null and headm != null and lodm != null, "model %s loads Body, Body_Head and Body_LOD1" % MODELS[i]):
			continue
		var tris := _tris(body.mesh) + _tris(headm.mesh)
		var lod_tris := _tris(lodm.mesh)
		var box := body.mesh.get_aabb().merge(headm.mesh.get_aabb())
		t.log_line("%-15s tris %d (LOD1 %d = %.0f %%), height %.3f m, width %.3f m, feet at %.3f m" % [MODELS[i], tris, lod_tris,
				100.0 * lod_tris / maxf(1.0, tris), box.size.y, box.size.x, box.position.y])
		t.check(tris <= MAX_TRIS and lod_tris <= tris * 0.3 and lod_tris >= tris * 0.15, "model %s: %d triangles (<= %d), LOD1 %d" % [MODELS[i], tris, MAX_TRIS, lod_tris])
		t.check(box.size.y > 1.70 and box.size.y < 1.98 and absf(box.position.y) < 0.03, "model %s: %.2f m tall, feet on the ground" % [MODELS[i], box.size.y])
		t.check(_skinned(mv), "model %s: skinned to the shared skeleton" % MODELS[i])

	# --- three armed characters: pistol, rifle, melee ----------------------------------------------
	var armed := [["player_default", 0, "pistol"], ["police", 3, "assault_rifle"], ["gang", 6, "bat"]]
	var aim_pose := {"UpperArm_R": [["U", 78]], "LowerArm_R": [["X", 90]], "UpperArm_L": [["F", -76]], "LowerArm_L": [["U", -14]]}
	var side_pose := {"UpperArm_R": [["F", 76]], "LowerArm_R": [["U", 14]], "UpperArm_L": [["F", -76]], "LowerArm_L": [["U", -14]]}
	for i in armed.size():
		var gv := ps.instantiate() as Node3D
		gv.name = "Grip_%d_%s" % [i, armed[i][2]]
		_stage.add_child(gv)
		gv.position = Vector3(VARIETY_X + (i - 1) * 1.15, 0.0, -14.0)
		gv.rotation.y = deg_to_rad(-38.0)
		gv.call("randomize_appearance", armed[i][0], int(armed[i][1]))
		_apply_named_pose(gv, aim_pose if i < 2 else side_pose)
		var wpath := WEAPON_DIR + str(armed[i][2]) + ".glb"
		if ResourceLoader.exists(wpath):
			var wps := load(wpath) as PackedScene
			var socket := gv.call("get_bone_attachment", "Hand_R") as Node3D
			if wps != null and socket != null:
				var w := wps.instantiate() as Node3D
				socket.add_child(w)
				w.transform = _grip_transform(gv)
				for c in w.find_children("Att_*", "", true, false) + w.find_children("Col_*", "", true, false):
					if c is Node3D:
						(c as Node3D).visible = false
		else:
			t.log_line("weapon model missing (not an error for this test): " + wpath)
		_grip.append(gv)
	var g_att := _grip[0].call("get_grip_transform", "Hand_R") as Transform3D
	t.check(g_att.origin.length() > 0.03 and g_att.origin.length() < 0.2, "get_grip_transform puts the grip in the palm (%.3f m from the wrist)" % g_att.origin.length())
	_grip[0].call("set_head_visible", false)
	var head0 := _grip[0].call("get_part_node", "Body_Head") as MeshInstance3D
	t.check(head0 != null and head0.cast_shadow == GeometryInstance3D.SHADOW_CASTING_SETTING_SHADOWS_ONLY,
			"set_head_visible(false) turns the head into a shadow-only mesh (first person)")
	_grip[0].call("set_head_visible", true)
	t.check(head0 != null and head0.cast_shadow != GeometryInstance3D.SHADOW_CASTING_SETTING_SHADOWS_ONLY, "set_head_visible(true) restores it")

	# --- screenshots (windowed only) ----------------------------------------------------------
	await t.wait_frames(6)
	_look(Vector3(0.0, 1.55, -5.9), Vector3(0.15, 1.12, 0.6), 39.0)
	await t.wait_frames(6)
	await t.shot("chr_lineup")
	_look(Vector3(-1.45, 1.52, -2.3), Vector3(-1.45, 1.22, 0.0), 40.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_close")
	_look(Vector3(1.5, 1.52, -2.3), Vector3(1.5, 1.22, 0.0), 40.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_close2")
	# backs: the backdrop wall and the extra characters behind it are hidden for this one
	_wall.visible = false
	_sun.rotation_degrees = Vector3(-42.0, 25.0, 0.0)      # light the side the camera now looks at
	for e in _extras:
		e.visible = false
	for e in _clip_chars:
		e.visible = false
	_look(Vector3(0.9, 2.5, 7.4), Vector3(0.15, 1.05, 0.9), 39.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_back")
	_wall.visible = true
	# Blender clips, seen from the side (Idle | Walk x3 | Run x2), in front of the wall's back side
	if _clip_chars.size() > 0:
		for e in _clip_chars:
			e.visible = true
		_look(Vector3(0.0, 1.35, 14.4), Vector3(0.0, 0.92, 7.5), 39.0)
		await t.wait_frames(4)
		await t.shot("chr_lineup_clips")
	_sun.rotation_degrees = Vector3(-42.0, 205.0, 0.0)
	# posed characters
	var pose_names := ["walk", "seated", "aim", "crouch", "walk", "seated"]
	for i in 6:
		_apply_pose(_chars[i], pose_names[i])
		if pose_names[i] == "seated":
			_chars[i].position.y -= 0.42
		elif pose_names[i] == "crouch":
			_chars[i].position.y -= 0.30
	for i in range(6, _chars.size()):
		_apply_pose(_chars[i], pose_names[(i + 2) % 6])
	_look(Vector3(-3.4, 1.5, -5.0), Vector3(0.0, 0.95, 0.4), 39.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_poses")
	# the eight models: front, back, faces
	for e in _grip:
		e.visible = false
	_look(Vector3(VARIETY_X, 1.25, -7.4), Vector3(VARIETY_X, 0.95, 0.0), 39.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_models")
	for w in _vwalls:
		if w.position.z > 0.0:
			w.visible = false
	_sun.rotation_degrees = Vector3(-42.0, 25.0, 0.0)
	_look(Vector3(VARIETY_X, 1.25, 7.4), Vector3(VARIETY_X, 0.95, 0.0), 39.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_models_back")
	for w in _vwalls:
		w.visible = true
	_sun.rotation_degrees = Vector3(-42.0, 205.0, 0.0)
	_look(Vector3(VARIETY_X - 1.8, 1.55, -3.3), Vector3(VARIETY_X - 1.8, 1.45, 0.0), 34.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_faces")
	_look(Vector3(VARIETY_X + 1.8, 1.55, -3.3), Vector3(VARIETY_X + 1.8, 1.45, 0.0), 34.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_faces2")
	for e in _models:
		e.visible = false
	for e in _grip:
		e.visible = true
	_look(Vector3(VARIETY_X + 0.2, 1.35, -16.6), Vector3(VARIETY_X + 0.1, 1.12, -14.0), 36.0)
	await t.wait_frames(4)
	await t.shot("chr_lineup_grip")
	t.finish()


func _contract_skeleton(skel: Skeleton3D) -> bool:
	if skel == null or skel.get_bone_count() != BONES.size():
		return false
	for b in BONES.size():
		if skel.get_bone_name(b) != BONES[b]:
			return false
	return true


func _skinned(v: Node3D) -> bool:
	var skel := v.call("get_skeleton") as Skeleton3D
	if skel == null:
		return false
	var n := 0
	for c in skel.get_children():
		if c is MeshInstance3D:
			var mi := c as MeshInstance3D
			if mi.mesh == null or mi.skin == null or mi.skin.get_bind_count() < 1:
				return false
			n += 1
	return n == PARTS.size()


func _tris(mesh: Mesh) -> int:
	var n := 0
	if mesh is ArrayMesh:
		var am := mesh as ArrayMesh
		for s in am.get_surface_count():
			var il := am.surface_get_array_index_len(s)
			n += (il if il > 0 else am.surface_get_array_len(s)) / 3
	return n


func _grip_transform(v: Node3D) -> Transform3D:
	# the same canonical grip the weapons module uses (HumanoidAnimator, PLAYER module) when present
	if ResourceLoader.exists(ANIMATOR_SCRIPT):
		var scr := load(ANIMATOR_SCRIPT) as Script
		if scr != null:
			for m: Dictionary in scr.get_script_method_list():
				if m.get("name", "") == "get_grip_transform":
					var g: Variant = scr.call("get_grip_transform", v.call("get_skeleton"), "Hand_R")
					if g is Transform3D:
						return g
	return v.call("get_grip_transform", "Hand_R") as Transform3D


func _build_variety_stage() -> void:
	var floor_mat := StandardMaterial3D.new()
	floor_mat.albedo_color = Color("#cfc8b8")
	floor_mat.roughness = 0.95
	var floor_mesh := MeshInstance3D.new()
	var bm := BoxMesh.new()
	bm.size = Vector3(18.0, 0.2, 30.0)
	floor_mesh.mesh = bm
	floor_mesh.material_override = floor_mat
	floor_mesh.position = Vector3(VARIETY_X, -0.1, -6.0)
	_stage.add_child(floor_mesh)
	var wall_mat := StandardMaterial3D.new()
	wall_mat.albedo_color = Color("#f3e7d0")
	wall_mat.roughness = 1.0
	for z: float in [2.2, -11.6]:
		var wall := MeshInstance3D.new()
		var wb := BoxMesh.new()
		wb.size = Vector3(18.0, 7.0, 0.3)
		wall.mesh = wb
		wall.material_override = wall_mat
		wall.position = Vector3(VARIETY_X, 3.0, z)
		_stage.add_child(wall)
		_vwalls.append(wall)


func _apply_pose(v: Node3D, pose_name: String) -> void:
	_apply_named_pose(v, POSES[pose_name])


func _apply_named_pose(v: Node3D, pose: Dictionary) -> void:
	v.call("set_static_pose", "tpose")
	for bone: String in pose.keys():
		var q := Basis.IDENTITY
		for step: Array in pose[bone]:
			var axis := Vector3.RIGHT
			if step[0] == "F":
				axis = Vector3.FORWARD
			elif step[0] == "U":
				axis = Vector3.UP
			q = Basis(axis, deg_to_rad(float(step[1]))) * q
		v.call("pose_bone_model", bone, q)


func _look(from: Vector3, at: Vector3, fov: float) -> void:
	_cam.position = from
	_cam.look_at(_stage.to_global(at), Vector3.UP)
	_cam.fov = fov
	_cam.make_current()


func _build_stage() -> void:
	_stage = Node3D.new()
	_stage.name = "ChrLineupStage"
	add_child(_stage)
	_stage.global_position = ORIGIN
	var floor_mat := StandardMaterial3D.new()
	floor_mat.albedo_color = Color("#cfc8b8")
	floor_mat.roughness = 0.95
	var floor_mesh := MeshInstance3D.new()
	var bm := BoxMesh.new()
	bm.size = Vector3(26.0, 0.2, 22.0)
	floor_mesh.mesh = bm
	floor_mesh.material_override = floor_mat
	floor_mesh.position = Vector3(0.0, -0.1, 2.0)
	_stage.add_child(floor_mesh)
	var step_mesh := MeshInstance3D.new()
	var sb := BoxMesh.new()
	sb.size = Vector3(7.6, 0.55, 1.5)
	step_mesh.mesh = sb
	var step_mat := StandardMaterial3D.new()
	step_mat.albedo_color = Color("#a9a292")
	step_mat.roughness = 0.95
	step_mesh.material_override = step_mat
	step_mesh.position = Vector3(0.3, 0.275, 1.75)
	_stage.add_child(step_mesh)
	var wall := MeshInstance3D.new()
	var wb := BoxMesh.new()
	wb.size = Vector3(26.0, 9.0, 0.3)
	wall.mesh = wb
	var wall_mat := StandardMaterial3D.new()
	wall_mat.albedo_color = Color("#8fcae8")
	wall_mat.roughness = 1.0
	wall.material_override = wall_mat
	wall.position = Vector3(0.0, 4.0, 4.6)
	_stage.add_child(wall)
	_wall = wall
	var sun := DirectionalLight3D.new()
	sun.name = "TestSun"
	sun.light_color = Color("#fff1dc")
	sun.light_energy = 1.25
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 40.0
	_stage.add_child(sun)
	sun.rotation_degrees = Vector3(-42.0, 205.0, 0.0)
	_sun = sun
	var fill := DirectionalLight3D.new()
	fill.name = "TestFill"
	fill.light_color = Color("#bcd8ff")
	fill.light_energy = 0.35
	fill.shadow_enabled = false
	_stage.add_child(fill)
	fill.rotation_degrees = Vector3(-20.0, 140.0, 0.0)
	_cam = Camera3D.new()
	_cam.name = "LineupCamera"
	_cam.near = 0.1
	_cam.far = 200.0
	_stage.add_child(_cam)
	# own environment only when the game's environment system is not running
	var has_env := Game.get_system("environment") != null or not get_tree().root.find_children("*", "WorldEnvironment", true, false).is_empty()
	if not has_env:
		var env := Environment.new()
		env.background_mode = Environment.BG_COLOR
		env.background_color = Color("#8fcae8")
		env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
		env.ambient_light_color = Color("#c9d8ea")
		env.ambient_light_energy = 0.55
		env.tonemap_mode = Environment.TONE_MAPPER_FILMIC
		env.ssao_enabled = true
		var we := WorldEnvironment.new()
		we.name = "TestEnvironment"
		we.environment = env
		_stage.add_child(we)
	_look(Vector3(0.0, 1.55, -5.9), Vector3(0.15, 1.12, 0.6), 39.0)
