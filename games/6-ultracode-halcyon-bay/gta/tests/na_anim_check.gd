extends Node
## Procedural animation of every animal GLB through the REAL AnimalRig (Hyper3D experiment check):
##
##   tools\godot.ps1 -Mode headless -Frames 900 -UserArgs '--test=na_anim_check','--no_player','--disable=world,traffic,peds,police,wildlife'
##   tools\godot.ps1 -Mode window   -Frames 900 -UserArgs '--test=na_anim_check','--no_player','--disable=world,traffic,peds,police,wildlife'
##
## land: trot = diagonal pairs (Leg_FL with Leg_RR in phase, Leg_FL against Leg_FR), gallop amplitude,
##       graze pose = head pitched to the manifest angle, muzzle near the ground (grazers);
## bird: flapping wings (Wing_R / Wing_L about Z, mirrored), folded pose = wings along the flanks,
##       feet on the ground when standing; fish: tail beat about Y.
## Windowed: qa/screenshots/na_anim_trot.png, na_anim_graze.png, na_anim_birds.png, na_anim_fish.png.

const ORIGIN := Vector3(0.0, 300.0, 0.0)
const DT := 1.0 / 60.0


class FakeBody:
	extends RefCounted
	var death_t := 0.0
	var death_side := 1.0
	var anim_pose := "walk"
	var anim_speed := 0.0
	var action := ""
	var action_t := 0.0
	var action_dur := 1.0
	var look_yaw := 0.0
	var wag := 0.0
	var alert := 0.0
	var slope_pitch := 0.0
	var flap := 0.0
	var fold := 1.0
	var bank := 0.0


var _stage: Node3D
var _cam: Camera3D
var _items: Array = []          # [id, visual, rig, body, def]


func _ready() -> void:
	var t := TestHarness
	await t.wait_frames(4)
	_build_stage()
	var f := FileAccess.open(AnimalAssets.MANIFEST, FileAccess.READ)
	var list: Array = (JSON.parse_string(f.get_as_text()) as Dictionary)["animals"]
	var x := 0.0
	for e: Dictionary in list:
		var id := String(e["id"])
		var def := AnimalAssets.species_def(id)
		var ps := AnimalAssets.scene(id)
		if not t.check(not def.is_empty() and ps != null, "%s: species def + scene" % id):
			continue
		var holder := Node3D.new()
		holder.name = "A_" + id
		_stage.add_child(holder)
		var vis := ps.instantiate() as Node3D
		holder.add_child(vis)
		var sz: Vector3 = def["size_v"]
		holder.position = Vector3(x + sz.x * 0.5, (1.2 if String(def["kind"]) == "fish" else 0.0), 0.0)
		x += maxf(sz.x, 0.4) + 0.8
		var rig := AnimalRig.new()
		rig.setup(vis, def)
		var b := FakeBody.new()
		_items.append([id, vis, rig, b, def, holder])
	for it: Array in _items:
		var kind := String((it[4] as Dictionary)["kind"])
		match kind:
			"land":
				_check_land(it)
			"bird":
				_check_bird(it)
			"fish":
				_check_fish(it)
	if not t.is_headless():
		await _shots()
	t.finish()


func _run(it: Array, seconds: float, record: Array = []) -> Dictionary:
	var rig: AnimalRig = it[2]
	var b: FakeBody = it[3]
	var out := {}
	for part: String in record:
		out[part] = []
	var n := int(seconds / DT)
	for i in n:
		rig.update(b, DT)
		for part: String in record:
			var p: Node3D = rig.parts.get(part, null)
			if p != null:
				var axis := 0 if part.begins_with("Leg") else (2 if part.begins_with("Wing") else 1)
				(out[part] as Array).append(rad_to_deg(p.rotation[axis]))
	return out


func _corr(a: Array, b: Array) -> float:
	var n := mini(a.size(), b.size())
	if n < 3:
		return 0.0
	var ma := 0.0
	var mb := 0.0
	for i in n:
		ma += float(a[i])
		mb += float(b[i])
	ma /= n
	mb /= n
	var sab := 0.0
	var saa := 0.0
	var sbb := 0.0
	for i in n:
		var da := float(a[i]) - ma
		var db := float(b[i]) - mb
		sab += da * db
		saa += da * da
		sbb += db * db
	return sab / maxf(sqrt(saa * sbb), 1e-6)


func _amp(a: Array) -> float:
	var lo := 1e9
	var hi := -1e9
	for v: float in a:
		lo = minf(lo, v)
		hi = maxf(hi, v)
	return (hi - lo) * 0.5


func _check_land(it: Array) -> void:
	var t := TestHarness
	var id := String(it[0])
	var def: Dictionary = it[4]
	var b: FakeBody = it[3]
	var rig: AnimalRig = it[2]
	var legs := ["Leg_FL", "Leg_FR", "Leg_RL", "Leg_RR"]
	if rig.style == "hop":
		b.anim_speed = float(def.get("walk_speed", 1.0)) * 1.2
		_run(it, 1.5)
		var r := _run(it, 2.0, legs)
		t.check(_corr(r["Leg_FL"], r["Leg_FR"]) > 0.8 and _corr(r["Leg_RL"], r["Leg_RR"]) > 0.8 and _amp(r["Leg_FL"]) > 8.0,
				"%s: hop = front pair / hind pair together (amp %.0f deg)" % [id, _amp(r["Leg_FL"])])
	else:
		b.anim_speed = rig.speeds[1]                 # trot
		_run(it, 2.5)
		var r := _run(it, 3.0, legs)
		var c_diag := _corr(r["Leg_FL"], r["Leg_RR"])
		var c_side := _corr(r["Leg_FL"], r["Leg_FR"])
		t.check(c_diag > 0.8 and c_side < -0.5 and _amp(r["Leg_FL"]) > 15.0,
				"%s: trot = diagonal pairs (FL~RR %.2f, FL~FR %.2f, amp %.0f deg)" % [id, c_diag, c_side, _amp(r["Leg_FL"])])
		b.anim_speed = rig.speeds[2]                 # run / gallop
		_run(it, 2.5)
		var g := _run(it, 2.0, legs)
		t.check(_amp(g["Leg_FL"]) > 30.0, "%s: run swings the legs %.0f deg" % [id, _amp(g["Leg_FL"])])
	# graze: head down to the manifest pitch, muzzle lower than when standing
	b.anim_speed = 0.0
	b.anim_pose = "walk"
	_run(it, 2.0)
	var head: Node3D = rig.parts.get("Head", null)
	var tip := _muzzle_local(head)
	var stand_low := (head.global_transform * tip).y - (it[5] as Node3D).global_position.y
	b.anim_pose = "graze"
	_run(it, 3.0)
	var pitch := rad_to_deg(head.rotation.x) if head != null else 0.0
	var want := float(def.get("graze_head_pitch_deg", -65.0))
	var low := (head.global_transform * tip).y - (it[5] as Node3D).global_position.y
	t.log_line("%s: graze head pitch %.1f (manifest %.1f), muzzle %.3f m above the ground, shoulder %.2f" % [id, pitch, want, low, float(def["shoulder_height"])])
	t.check(absf(pitch - want) < 6.0 and low > -0.05, "%s: graze pose pitches the head to %.0f deg (muzzle %.2f m)" % [id, pitch, low])
	t.log_line("%s: muzzle %.2f m standing -> %.2f m grazing" % [id, stand_low, low])
	if "grazer" in (def.get("tags", []) as Array):
		# rigid head on a short neck: the head swings down, it does not have to touch the grass
		t.check(low < stand_low * 0.75, "%s (grazer): the muzzle goes down (%.2f -> %.2f m)" % [id, stand_low, low])
	b.anim_pose = "walk"
	b.anim_speed = rig.speeds[1]
	_run(it, 0.4)


func _check_bird(it: Array) -> void:
	var t := TestHarness
	var id := String(it[0])
	var b: FakeBody = it[3]
	var rig: AnimalRig = it[2]
	b.anim_pose = "fly"
	b.fold = 0.0
	b.flap = 1.0
	_run(it, 1.5)
	var r := _run(it, 1.5, ["Wing_L", "Wing_R"])
	t.check(_amp(r["Wing_R"]) > 30.0 and _corr(r["Wing_L"], r["Wing_R"]) < -0.9,
			"%s: flapping wings mirror each other (amp %.0f deg)" % [id, _amp(r["Wing_R"])])
	b.anim_pose = "idle"
	b.fold = 1.0
	b.flap = 0.0
	_run(it, 1.5)
	var vis: Node3D = it[1]
	var holder: Node3D = it[5]
	var body: Node3D = rig.parts.get("Body", null)
	var wl: Node3D = rig.parts.get("Wing_L", null)
	var wr: Node3D = rig.parts.get("Wing_R", null)
	var bb := _world_aabb(body)
	var wa := _world_aabb(wl).merge(_world_aabb(wr))
	var span_ratio := wa.size.x / maxf(bb.size.x, 0.01)
	t.log_line("%s: folded wings span %.3f m vs body %.3f m, lowest wing point %.3f m" % [id, wa.size.x, bb.size.x, wa.position.y - holder.global_position.y])
	t.check(span_ratio < 2.2 and wa.position.y - holder.global_position.y > -0.02, "%s: folded wings lie along the flanks (span x%.2f of the body)" % [id, span_ratio])
	var feet := _lowest_point(rig.parts.get("Legs", null)) - holder.global_position.y
	t.check(absf(feet) < 0.03, "%s: standing on its feet (lowest foot %.3f m)" % [id, feet])
	vis.set_meta("folded", true)


func _check_fish(it: Array) -> void:
	var t := TestHarness
	var id := String(it[0])
	var b: FakeBody = it[3]
	b.anim_speed = 1.5
	_run(it, 1.0)
	var r := _run(it, 3.0, ["Tail"])
	t.check(_amp(r["Tail"]) > 10.0, "%s: tail beats about Y (%.0f deg)" % [id, _amp(r["Tail"])])


## Muzzle = the head vertex furthest forward (-Z) in the part's rest space.
func _muzzle_local(n: Node3D) -> Vector3:
	var best := Vector3.ZERO
	if n == null or not (n is MeshInstance3D) or not ((n as MeshInstance3D).mesh is ArrayMesh):
		return best
	var am := (n as MeshInstance3D).mesh as ArrayMesh
	var bz := 1e9
	for s in am.get_surface_count():
		for p: Vector3 in am.surface_get_arrays(s)[Mesh.ARRAY_VERTEX]:
			if p.z < bz:
				bz = p.z
				best = p
	return best


func _world_aabb(n: Node3D) -> AABB:
	if n == null or not (n is MeshInstance3D) or (n as MeshInstance3D).mesh == null:
		return AABB()
	return n.global_transform * (n as MeshInstance3D).mesh.get_aabb()


func _lowest_point(n: Node3D) -> float:
	if n == null or not (n is MeshInstance3D):
		return 0.0
	var mi := n as MeshInstance3D
	var lo := 1e9
	var am := mi.mesh as ArrayMesh
	if am == null:
		return _world_aabb(n).position.y
	for s in am.get_surface_count():
		var v: PackedVector3Array = am.surface_get_arrays(s)[Mesh.ARRAY_VERTEX]
		for p in v:
			lo = minf(lo, (mi.global_transform * p).y)
	return lo


func _shots() -> void:
	var t := TestHarness
	# trot strip: every land animal mid-stride, seen from the side
	for it: Array in _items:
		var def: Dictionary = it[4]
		var b: FakeBody = it[3]
		b.anim_pose = "walk"
		if String(def["kind"]) == "land":
			b.anim_speed = (it[2] as AnimalRig).speeds[1]
		elif String(def["kind"]) == "bird":
			b.anim_pose = "idle" if (it[1] as Node3D).get_meta("folded", false) else "fly"
		else:
			b.anim_speed = 1.5
	for i in 40:
		for it: Array in _items:
			(it[2] as AnimalRig).update(it[3], DT)
		await get_tree().process_frame
	# side views: land animals turned to face -X, laid out along X by their length
	var lx := 0.0
	for it: Array in _items:
		if String((it[4] as Dictionary)["kind"]) == "land":
			var sz: Vector3 = (it[4] as Dictionary)["size_v"]
			(it[5] as Node3D).rotation.y = PI * 0.5
			(it[5] as Node3D).position.x = lx + sz.z * 0.5
			lx += sz.z + 0.5
	await _frame("land", "na_anim_trot")
	for it: Array in _items:
		var def: Dictionary = it[4]
		if String(def["kind"]) == "land":
			(it[3] as FakeBody).anim_speed = 0.0
			(it[3] as FakeBody).anim_pose = "graze"
	for i in 150:
		for it: Array in _items:
			(it[2] as AnimalRig).update(it[3], DT)
		await get_tree().process_frame
	await _frame("land", "na_anim_graze")
	# birds: one folded, one flapping each
	await _frame("bird", "na_anim_birds")
	await _frame("fish", "na_anim_fish")


func _frame(kind: String, shot: String) -> void:
	var box := AABB()
	var first := true
	for it: Array in _items:
		if String((it[4] as Dictionary)["kind"]) != kind:
			(it[5] as Node3D).visible = false
			continue
		(it[5] as Node3D).visible = true
		var holder: Node3D = it[5]
		var sz: Vector3 = (it[4] as Dictionary)["size_v"]
		if absf(holder.rotation.y) > 0.1:
			sz = Vector3(sz.z, sz.y, sz.x)
		var b := AABB(holder.global_position - Vector3(sz.x * 0.5, 0.0, sz.z * 0.5), sz)
		box = b if first else box.merge(b)
		first = false
	var c := box.get_center()
	var dist := maxf(box.size.x, box.size.y * 2.0) * 0.9 + 1.0
	_cam.global_position = c + Vector3(0.0, box.size.y * 0.35, dist)
	_cam.look_at(c, Vector3.UP)
	await TestHarness.wait_frames(4)
	await TestHarness.shot(shot)


func _build_stage() -> void:
	_stage = Node3D.new()
	add_child(_stage)
	_stage.global_position = ORIGIN
	var floor_mesh := MeshInstance3D.new()
	var bm := BoxMesh.new()
	bm.size = Vector3(80.0, 0.2, 30.0)
	floor_mesh.mesh = bm
	var fm := StandardMaterial3D.new()
	fm.albedo_color = Color("#b8c9a0")
	floor_mesh.material_override = fm
	_stage.add_child(floor_mesh)
	floor_mesh.position = Vector3(20.0, -0.1, 0.0)
	var sun := DirectionalLight3D.new()
	sun.light_energy = 1.2
	sun.shadow_enabled = true
	_stage.add_child(sun)
	sun.rotation_degrees = Vector3(-50.0, 30.0, 0.0)
	_cam = Camera3D.new()
	_cam.fov = 40.0
	_stage.add_child(_cam)
	_cam.make_current()
	if get_tree().root.find_children("*", "WorldEnvironment", true, false).is_empty():
		var env := Environment.new()
		env.background_mode = Environment.BG_COLOR
		env.background_color = Color("#8fcae8")
		env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
		env.ambient_light_color = Color("#c9d8ea")
		env.ambient_light_energy = 0.6
		var we := WorldEnvironment.new()
		we.environment = env
		_stage.add_child(we)
