extends Node
## Hyper3D experiment: do the eight Rodin people fit the eight Rodin cars?
##
##   tools\godot.ps1 -Mode headless -Frames 3000 -UserArgs '--test=chr_car_fit','--no_player','--disable=world,traffic,peds,police','--test-timeout=300'
##   tools\godot.ps1 -Mode window   -Frames 3000 -UserArgs '--test=chr_car_fit','--no_player','--disable=world,traffic,peds,police','--test-timeout=300'
##   optional '--fit_scale=0.92' evaluates another visual scale (default CharacterVisual.VISUAL_SCALE),
##   '--fit_cars=sports,taxi' only some cars.
##
## The Rodin car bodies are closed shells with opaque windows and inner liners / closed inner volumes
## (no modelled seats or dashboard), so only the OUTER skin matters: every height is measured to the
## last surface a ray crosses (test-only trimesh of the visible Body / door meshes, layer 20).
## Per car: outer roof above Seat_Driver / Seat_Passenger_1, outer floor under the seat, door opening
## (door mesh, or the greenhouse when the doors are part of the body), steering wheel, legroom.
## Per car x seat x model the visual sits in the seat like the game does it (child of the seat marker,
## HumanoidAnimator "seated_car", wheel_pos from SteeringWheel or the default) and is checked: head
## (every upper Body_Head vertex, posed with the Head bone) >= 8 cm under the outer roof, hips / knees /
## ankles / toes inside the body and above its floor, hands at the wheel (driver). Exits: the player
## capsule (r 0.35, h 1.8) at every Exit_ marker does not touch the car.
## It also prints, per seat and visual scale (1.0 / 0.95 / 0.90 / 0.85), the range of vertical seat
## moves that would satisfy every model ("dy [lo, hi]"; lo > hi = no fit at that scale).
## The windowed run saves qa/screenshots/chr_car_fit_<car>.png (see-through body, punk driving,
## firefighter as passenger).

const SCENE := "res://gta/scenes/characters/humanoid.tscn"
const ANIMATOR_SCRIPT := "res://gta/code/characters/humanoid_animator.gd"
const CARS := ["pickup", "muscle", "suv", "ambulance", "firetruck", "police_cruiser", "taxi", "sports"]
## the old cars that now carry a Rodin donor body (hyper3d_cars.VARIANTS) - checked with '--fit_variants'
const VARIANT_CARS := ["sedan", "compact", "van", "box_truck", "swat_van"]
const MODELS := ["player_m", "businessman", "athlete_f", "firefighter", "gangster", "pedestrian_f", "punk", "police_officer"]
const SEATS := ["Seat_Driver", "Seat_Passenger_1"]
const SCALES := [1.0, 0.95, 0.90, 0.85]
## what-if seat moves in the seat plane (seat-local metres): [inward, along z (- = forward)]
const SHIFTS := [[0.0, 0.0], [0.0, -0.06], [0.0, -0.12], [0.0, -0.18], [0.05, 0.0], [0.05, -0.06], [0.05, -0.12], [0.05, -0.18], [0.0, 0.06]]
const CABIN_LAYER := 1 << 19
const ORIGIN := Vector3(0.0, 300.0, 0.0)
const SPACING := 14.0
const HEAD_MARGIN := 0.08
## Accepted by the user (scale 0.90 chosen over 0.85): in the low sports-car body (and the compact, which
## carries the sports body) the two tallest hair styles keep less than 8 cm - [car, model] -> margin.
const HEAD_EXCEPTIONS := {"sports:punk": 0.05, "sports:athlete_f": 0.07, "compact:punk": 0.05, "compact:athlete_f": 0.07}
## body point -> clearance it needs above the outer floor (flesh / shoe under the joint)
const LEG_MARGIN := {"hips": 0.10, "knee": 0.07, "ankle": 0.06, "toe": 0.025}
const BASE_UP := 0.25            # floor / roof rays start this far above the seat marker
const CAPSULE_R := 0.35
const CAPSULE_H := 1.8

var _space: PhysicsDirectSpaceState3D
var _scale: float = 1.0
var _cam: Camera3D
var _cars: Array = []
var _no_feet: bool = false
var _shift: bool = false
var _dy: Dictionary = {}            # what-if seat moves: car -> metres (+ = up)
var _pedal_search: bool = false
var _verbose: bool = false


func _ready() -> void:
	var t := TestHarness
	await t.wait_frames(4)
	_scale = CharacterVisual.VISUAL_SCALE
	var only: PackedStringArray = []
	for a: String in OS.get_cmdline_user_args():
		if a.begins_with("--fit_scale="):
			_scale = float(a.substr(12))
		elif a.begins_with("--fit_cars="):
			only = a.substr(11).split(",")
		elif a == "--fit_shift":
			_shift = true
		elif a.begins_with("--fit_dy="):
			for kv: String in a.substr(9).split(","):
				var pr := kv.split(":")
				if pr.size() == 2:
					_dy[pr[0]] = float(pr[1])
		elif a == "--fit_pedal_search":
			_pedal_search = true
		elif a == "--fit_verbose":
			_verbose = true
		elif a == "--fit_nofeet":
			_no_feet = true            # what-if: feet placed by a per-car footwell marker
	t.log_line("visual scale under test: %.3f" % _scale)
	var ps := load(SCENE) as PackedScene
	var anim_script := load(ANIMATOR_SCRIPT) as Script
	if not t.check(ps != null and anim_script != null, "humanoid scene and animator load"):
		t.finish(false, "missing scene")
		return
	_build_stage()
	_space = get_viewport().world_3d.direct_space_state
	var report: Array = []
	var cars: Array = CARS.duplicate()
	if OS.get_cmdline_user_args().has("--fit_variants") or not only.is_empty():
		cars.append_array(VARIANT_CARS)
	for ci in cars.size():
		var id: String = cars[ci]
		if not only.is_empty() and not only.has(id):
			continue
		var xf := Transform3D(Basis.IDENTITY, ORIGIN + Vector3(ci * SPACING, 0.0, 0.0))
		var car := Game.spawn_vehicle(id, xf, {}) as Node3D
		if not t.check(car != null, "%s spawns" % id):
			continue
		if car is RigidBody3D:
			(car as RigidBody3D).freeze = true
		await t.wait_frames(2)
		car.global_transform = xf
		var cabin := _build_cabin(car)
		await t.wait_physics_frames(2)
		var info := _measure_car(id, car)
		var visuals: Array = []
		for si in SEATS.size():
			var seat := car.find_child(SEATS[si], true, false) as Node3D
			if not t.check(seat != null, "%s has %s" % [id, SEATS[si]]):
				continue
			var vis := ps.instantiate() as Node3D
			vis.set("default_archetype", "")
			seat.add_child(vis)
			vis.transform = Transform3D(Basis.IDENTITY, Vector3(0.0, float(_dy.get(id, 0.0)), 0.0))
			vis.call("apply_appearance", {"model": "player_m"})
			var arm := vis.get_node_or_null("Armature") as Node3D
			if arm != null:
				arm.scale = Vector3.ONE * _scale
			var anim := anim_script.new() as Node
			vis.add_child(anim)
			anim.call("setup", vis.call("get_skeleton"))
			# the game (player.set_seated_tuning): wheel_pos from the car's SteeringWheel part and pedal_pos
			# from its Pedals marker, both in the character root's space (the animator divides by its scale)
			var wheel_local := Vector3(0.0, 0.33, -0.43)
			var sw := car.find_child("SteeringWheel", true, false) as Node3D
			if sw != null:
				var l := seat.global_transform.affine_inverse() * sw.global_position
				if l.length() < 1.2 and l.z < -0.15:
					wheel_local = l
			anim.set("wheel_pos", wheel_local)
			var pp: Vector3 = car.call("get_pedal_pos") if car.has_method("get_pedal_pos") else Vector3.ZERO
			anim.set("pedal_pos", pp if pp != Vector3.ZERO else Vector3(0.115, -0.33, -0.60))
			info["pedals"] = "%.2f %.2f" % [pp.y, pp.z] if pp != Vector3.ZERO else "default"
			anim.call("set_state", "seated_car", 0.0)
			anim.call("snap")
			visuals.append([vis, seat, si, wheel_local])
		await t.wait_frames(3)
		for e: Array in visuals:
			var vis := e[0] as Node3D
			var seat := e[1] as Node3D
			var si := int(e[2])
			var legs := _check_legs(id, vis, seat)
			var lo: Array = legs["lo"]
			var hi: Array = []
			for _s in SCALES:
				hi.append(9.0)
			var lo_sh: Array = legs["lo_sh"]
			var hi_sh: Array = []
			for _k in SHIFTS.size() * SCALES.size():
				hi_sh.append(9.0)
			var head_top := 0.0
			var head_clear := 9.0
			for m: String in MODELS:
				vis.call("apply_appearance", {"model": m})
				var r := _check_head(id, vis, seat, m)
				head_top = maxf(head_top, float(r["top"]))
				head_clear = minf(head_clear, float(r["clear"]))
				for k in SCALES.size():
					hi[k] = minf(float(hi[k]), float((r["hi"] as Array)[k]))
				for k in hi_sh.size():
					hi_sh[k] = minf(float(hi_sh[k]), float((r["hi_sh"] as Array)[k]))
			if si == 0:
				_check_hands(id, vis, seat, (e[3] as Vector3) + vis.position)
				if _pedal_search:
					info["pedal_fit"] = await _search_pedals(id, vis, seat)
			info[SEATS[si]] = {"lo": lo, "hi": hi, "lo_sh": lo_sh, "hi_sh": hi_sh, "head_top": head_top, "head_clear": head_clear,
				"hips_floor": legs["hips_floor"], "legs_out": legs["out"]}
			vis.call("apply_appearance", {"model": "punk" if si == 0 else "firefighter"})
		_check_exits(id, car)
		report.append(info)
		if not t.is_headless():
			_ghost(car)
			var p := car.global_position
			_cam.global_position = p + Vector3(-4.6, 1.9, 1.0)
			_cam.look_at(p + Vector3(0.0, 1.0 if id != "firetruck" else 1.6, -0.3), Vector3.UP)
			await t.wait_frames(4)
			await t.shot("chr_car_fit_" + id)
		cabin.queue_free()
	_print_report(report)
	t.finish()


# --- cabin ---------------------------------------------------------------------------------------

func _cabin_meshes(car: Node3D) -> Array:
	var out: Array = []
	for n in car.find_children("*", "MeshInstance3D", true, false):
		var mi := n as MeshInstance3D
		var nm := String(mi.name)
		if mi.mesh == null or not mi.is_visible_in_tree():
			continue
		if nm.contains("LOD") or nm.begins_with("Wheel") or nm.begins_with("Col_") or nm.begins_with("Light") or nm.begins_with("Siren"):
			continue
		out.append(mi)
	return out


func _build_cabin(car: Node3D) -> Node3D:
	var root := Node3D.new()
	root.name = "Cabin_" + car.name
	add_child(root)
	for mi: MeshInstance3D in _cabin_meshes(car):
		var shape := mi.mesh.create_trimesh_shape()
		if shape == null:
			continue
		shape.backface_collision = true
		var body := StaticBody3D.new()
		body.collision_layer = CABIN_LAYER
		body.collision_mask = 0
		var cs := CollisionShape3D.new()
		cs.shape = shape
		body.add_child(cs)
		root.add_child(body)
		body.global_transform = mi.global_transform
	return root


func _ray(from: Vector3, to: Vector3) -> Dictionary:
	var q := PhysicsRayQueryParameters3D.create(from, to, CABIN_LAYER)
	q.hit_back_faces = true
	q.hit_from_inside = false
	return _space.intersect_ray(q)


## Distance along `dir` to the first surface (-1 = no hit).
func _cast(from: Vector3, dir: Vector3, dist: float = 8.0) -> float:
	var h := _ray(from, from + dir * dist)
	return from.distance_to(h["position"]) if not h.is_empty() else -1.0


## Distance along `dir` to the OUTER shell = the last surface the ray crosses (-1 = none).
func _cast_out(from: Vector3, dir: Vector3, dist: float = 8.0) -> float:
	var o := from
	var last := -1.0
	for _i in 48:
		var h := _ray(o, from + dir * dist)
		if h.is_empty():
			break
		var hp: Vector3 = h["position"]
		last = from.distance_to(hp)
		o = hp + dir * 0.002
		if last >= dist - 0.01:
			break
	return last


## Inside the outer shell: the rays down, forward, left and right all hit it (a leg can only poke out
## there; up / back are skipped because some Rodin bodies are open there, e.g. the firetruck).
func _inside(p: Vector3, basis: Basis) -> bool:
	return _misses(p, basis).is_empty()


func _misses(p: Vector3, basis: Basis) -> PackedStringArray:
	var out: PackedStringArray = []
	var names := ["+x", "-x", "down", "fwd"]
	var dirs := [basis.x, -basis.x, -basis.y, -basis.z]
	for i in dirs.size():
		if _cast(p, (dirs[i] as Vector3).normalized(), 8.0) < 0.0:
			out.append(names[i])
	return out


func _measure_car(id: String, car: Node3D) -> Dictionary:
	var b := car.global_transform.basis
	var info := {"id": id}
	var sd := car.find_child("Seat_Driver", true, false) as Node3D
	var sp := sd.global_position
	info["seat_y"] = sp.y - car.global_position.y
	for s: String in SEATS:
		var sn := car.find_child(s, true, false) as Node3D
		info["roof_" + s] = _cast_out(sn.global_position, b.y, 4.0) if sn != null else -1.0
	info["floor"] = _cast_out(sp + b.y * BASE_UP, -b.y, 3.0) - BASE_UP
	# door: separate door mesh, else the greenhouse along the seat line (outer roof > seat + 0.75)
	var door := car.find_child("Door_FL", true, false) as MeshInstance3D
	if door == null:
		door = car.find_child("Door_RL", true, false) as MeshInstance3D
	var z0 := 9.0
	var z1 := -9.0
	var h := 0.0
	for k in 61:
		var dz := -2.0 + k * 0.066
		var o := sp + b.z * dz
		var up := _cast_out(o, b.y, 4.0)
		if up > 0.75:
			z0 = minf(z0, dz)
			z1 = maxf(z1, dz)
			h = maxf(h, up + float(info["floor"]))
	info["greenhouse"] = "%.2f x %.2f" % [maxf(z1 - z0, 0.0), h]
	if door != null and door.mesh != null:
		var bb := door.global_transform * door.mesh.get_aabb()
		info["door"] = "%s %.2f x %.2f" % [door.name, bb.size.z, bb.size.y]
	else:
		info["door"] = "in the body"
	var sw := car.find_child("SteeringWheel", true, false) as Node3D
	info["wheel_h"] = "%.2f" % (sw.global_position.y - sp.y) if sw != null else "none"
	info["legroom"] = _cast_out(sp - b.y * 0.15, -b.z, 4.0)
	return info


# --- seated checks -------------------------------------------------------------------------------

func _bone_pose_xf(skel: Skeleton3D, bone: String) -> Transform3D:
	return skel.global_transform * skel.get_bone_global_pose(skel.find_bone(bone))


## Rest point (skeleton space) carried along with `bone` into the posed world.
func _posed(skel: Skeleton3D, bone: String, rest_point: Vector3) -> Vector3:
	var i := skel.find_bone(bone)
	return skel.global_transform * (skel.get_bone_global_pose(i) * (skel.get_bone_global_rest(i).affine_inverse() * rest_point))


## Height of the outer roof (up) or floor (down) above the seat marker, straight over / under `p`.
func _shell_rel(seat: Node3D, p: Vector3, down: bool) -> float:
	var up := seat.global_transform.basis.y.normalized()
	var rel := (p - seat.global_position).dot(up)
	var base := p - up * (rel - BASE_UP)
	var d := _cast_out(base, -up if down else up, 4.0)
	if d < 0.0:
		return -9.0 if not down else 9.0
	return BASE_UP - d if down else BASE_UP + d


func _check_head(id: String, vis: Node3D, seat: Node3D, model: String) -> Dictionary:
	var skel := vis.call("get_skeleton") as Skeleton3D
	var up := seat.global_transform.basis.y.normalized()
	var head_mi := vis.call("get_part_node", "Body_Head") as MeshInstance3D
	var r := {"top": 0.0, "clear": 9.0, "hi": [-9.0, -9.0, -9.0, -9.0]}
	if head_mi == null or head_mi.mesh == null or head_mi.skin == null:
		TestHarness.check(false, "%s %s %s: Body_Head mesh with a skin" % [id, seat.name, model])
		return r
	var skin := head_mi.skin
	var bind := Transform3D.IDENTITY
	for k in skin.get_bind_count():
		var bn := String(skin.get_bind_name(k))
		if bn == "" and skin.get_bind_bone(k) >= 0:
			bn = skel.get_bone_name(skin.get_bind_bone(k))
		if bn == "Head":
			bind = skin.get_bind_pose(k)
	var hx := skel.global_transform * skel.get_bone_global_pose(skel.find_bone("Head")) * bind
	var am := head_mi.mesh as ArrayMesh
	var pts: PackedVector3Array = []
	for s in am.get_surface_count():
		pts.append_array(am.surface_get_arrays(s)[Mesh.ARRAY_VERTEX])
	var ymax := -9.0
	for v in pts:
		ymax = maxf(ymax, v.y)
	var hi: Array = [9.0, 9.0, 9.0, 9.0]
	var hi_sh: Array = []
	for _k in SHIFTS.size() * SCALES.size():
		hi_sh.append(9.0)
	var inward := -signf(seat.position.x) * seat.global_transform.basis.x.normalized()
	var fwd_z := seat.global_transform.basis.z.normalized()
	var top := -9.0
	var clear := 9.0
	var through := 0
	var n := 0
	for v in pts:
		if v.y < ymax - 0.18:
			continue
		n += 1
		if n % 2 == 0:
			continue                    # every other vertex is plenty (~1 cm apart)
		var w := hx * v
		var h_rel := (w - seat.global_position).dot(up)
		var roof := _shell_rel(seat, w, false)
		top = maxf(top, h_rel)
		if roof < -1.0:
			through += 1
			continue
		clear = minf(clear, roof - h_rel)
		for k in SCALES.size():
			hi[k] = minf(float(hi[k]), roof - h_rel * float(SCALES[k]) / _scale - HEAD_MARGIN)
		if _shift:
			for j in SHIFTS.size():
				var off: Vector3 = inward * float(SHIFTS[j][0]) + fwd_z * float(SHIFTS[j][1])
				var roof_j := _shell_rel(seat, w + off, false) if (j > 0) else roof
				for k in SCALES.size():
					var idx := j * SCALES.size() + k
					hi_sh[idx] = minf(float(hi_sh[idx]), roof_j - h_rel * float(SCALES[k]) / _scale - HEAD_MARGIN if roof_j > -1.0 else -9.0)
	r["top"] = top
	r["clear"] = clear if through == 0 else -1.0
	r["hi"] = hi if through == 0 else [-9.0, -9.0, -9.0, -9.0]
	r["hi_sh"] = hi_sh
	var need := float(HEAD_EXCEPTIONS.get(id + ":" + model, HEAD_MARGIN))
	TestHarness.check(through == 0 and clear >= need,
			"%s %s %s: head top %.2f m above the seat, %.3f m under the outer roof%s%s" % [id, seat.name, model, top, clear,
			("" if through == 0 else ", %d vertices outside the body" % through),
			(" (accepted exception: >= %.2f m)" % need if need < HEAD_MARGIN else "")])
	return r


## Lowest ankle target (seat-local y, z) that keeps ankles / toes inside the body and above its floor.
func _search_pedals(id: String, vis: Node3D, seat: Node3D) -> String:
	var anim := vis.find_child("*", false, false)
	for c in vis.get_children():
		if c.has_method("set_state"):
			anim = c
	var keep: Vector3 = anim.get("pedal_pos")
	var found := ""
	for z: float in [-0.60, -0.52, -0.44, -0.36, -0.68, -0.76, -0.84, -0.92, -1.0]:
		var y := -0.33
		while y <= 0.13:
			anim.set("pedal_pos", Vector3(0.115, y, z))
			anim.call("snap")
			await TestHarness.wait_frames(2)
			var legs := _check_legs(id, vis, seat, true)
			if (legs["out"] as PackedStringArray).is_empty():
				if found == "" or y < float(found.split(" ")[0]) - 0.001:
					found = "%.2f %.2f" % [y, z]
				break
			if _verbose and (absf(y + 0.33) < 0.001 or y > -0.02):
				TestHarness.log_line("  pedal %s y %.2f z %.2f: %s" % [id, y, z, str(legs["out"])])
			y += 0.03
	anim.set("pedal_pos", keep)
	anim.call("snap")
	await TestHarness.wait_frames(2)
	TestHarness.log_line("PEDALS %s: %s (seat-local y z, after dy %+.2f)" % [id, found if found != "" else "none fits", float(_dy.get(id, 0.0))])
	return found


func _check_legs(id: String, vis: Node3D, seat: Node3D, quiet: bool = false) -> Dictionary:
	var skel := vis.call("get_skeleton") as Skeleton3D
	var b := seat.global_transform.basis.orthonormalized()
	var up := b.y
	var pts := {"hips": _bone_pose_xf(skel, "Hips").origin}
	for side: String in ["_L", "_R"]:
		pts["knee" + side] = _bone_pose_xf(skel, "LowerLeg" + side).origin
		pts["ankle" + side] = _bone_pose_xf(skel, "Foot" + side).origin
		var foot_rest := skel.get_bone_global_rest(skel.find_bone("Foot" + side)).origin
		pts["toe" + side] = _posed(skel, "Foot" + side, foot_rest + Vector3(0.0, -0.06, -0.17))
	var lo: Array = [-9.0, -9.0, -9.0, -9.0]
	var lo_sh: Array = []
	for _k in SHIFTS.size() * SCALES.size():
		lo_sh.append(-9.0)
	var inward := -signf(seat.position.x) * b.x
	var out: PackedStringArray = []
	var hips_floor := 0.0
	for key: String in pts.keys():
		var p: Vector3 = pts[key]
		var margin := float(LEG_MARGIN[key.trim_suffix("_L").trim_suffix("_R")])
		var f_rel := (p - seat.global_position).dot(up)
		var floor_rel := _shell_rel(seat, p, true)
		if key == "hips":
			hips_floor = f_rel - floor_rel
		if floor_rel > 8.0 or not _inside(p, b) or f_rel - floor_rel < margin:
			out.append(("%s (%.2f above the floor)" % [key, f_rel - floor_rel] if floor_rel < 8.0 else key + " (outside)") + (" miss " + ",".join(_misses(p, b)) if _verbose else ""))
		if _no_feet and (key.begins_with("ankle") or key.begins_with("toe")):
			continue
		for k in SCALES.size():
			lo[k] = maxf(float(lo[k]), (floor_rel if floor_rel < 8.0 else f_rel + 0.5) - f_rel * float(SCALES[k]) / _scale + margin)
		if _shift:
			for j in SHIFTS.size():
				var off: Vector3 = inward * float(SHIFTS[j][0]) + b.z * float(SHIFTS[j][1])
				var fl := _shell_rel(seat, p + off, true)
				for k in SCALES.size():
					var idx := j * SCALES.size() + k
					lo_sh[idx] = maxf(float(lo_sh[idx]), (fl if fl < 8.0 else f_rel + 0.5) - f_rel * float(SCALES[k]) / _scale + margin)
	if not quiet:
		TestHarness.check(out.is_empty(), "%s %s: hips, knees, ankles and toes inside the body, above its floor %s" % [id, seat.name, "" if out.is_empty() else str(out)])
	return {"lo": lo, "lo_sh": lo_sh, "out": out, "hips_floor": hips_floor}


func _check_hands(id: String, vis: Node3D, seat: Node3D, wheel_local: Vector3) -> void:
	var skel := vis.call("get_skeleton") as Skeleton3D
	var hub := seat.global_transform * wheel_local
	var dl := absf(_bone_pose_xf(skel, "Hand_L").origin.distance_to(hub) - 0.165)
	var dr := absf(_bone_pose_xf(skel, "Hand_R").origin.distance_to(hub) - 0.165)
	TestHarness.check(maxf(dl, dr) < 0.09 and _inside(hub, seat.global_transform.basis.orthonormalized()),
			"%s %s: hands at the wheel (%.3f / %.3f m off the rim), wheel inside the body" % [id, seat.name, dl, dr])


func _check_exits(id: String, car: Node3D) -> void:
	var cap := CapsuleShape3D.new()
	cap.radius = CAPSULE_R
	cap.height = CAPSULE_H
	var mask := 0xFFFFFFFF & ~CABIN_LAYER
	if car is CollisionObject3D:
		mask = (car as CollisionObject3D).collision_layer
	for n in car.find_children("Exit_*", "Node3D", true, false):
		var ex := n as Node3D
		var q := PhysicsShapeQueryParameters3D.new()
		q.shape = cap
		q.transform = Transform3D(Basis.IDENTITY, ex.global_position + Vector3(0.0, CAPSULE_H * 0.5 + 0.05, 0.0))
		q.collision_mask = mask
		var touches := false
		for h: Dictionary in _space.intersect_shape(q, 8):
			if h.get("collider") == car:
				touches = true
		TestHarness.check(not touches, "%s %s: the player capsule there is clear of the car" % [id, ex.name])


func _print_report(report: Array) -> void:
	var t := TestHarness
	for info: Dictionary in report:
		if info.has("pedal_fit"):
			t.log_line("pedal fit %-15s %s" % [info["id"], info["pedal_fit"]])
	t.log_line("CAR             seat_y  roof^drv roof^pas  floor_v  door                     greenhouse  wheel  legroom  head_top  head_clear(drv/pas)")
	for info: Dictionary in report:
		var d: Dictionary = info.get("Seat_Driver", {})
		var p: Dictionary = info.get("Seat_Passenger_1", {})
		t.log_line("%-15s %5.2f   %5.2f    %5.2f    %5.2f    %-24s %-11s %-6s %5.2f    %5.2f     %+.3f / %+.3f" % [info["id"], info["seat_y"],
			info["roof_Seat_Driver"], info["roof_Seat_Passenger_1"], info["floor"], info["door"], info["greenhouse"], info["wheel_h"],
			info["legroom"], float(d.get("head_top", 0.0)), float(d.get("head_clear", 0.0)), float(p.get("head_clear", 0.0))])
	t.log_line("seat move ranges dy [lo, hi] in metres (lo: legs / hips above the outer floor, hi: heads 8 cm under the roof)")
	for info: Dictionary in report:
		for s: String in SEATS:
			if not info.has(s):
				continue
			var e: Dictionary = info[s]
			var parts: PackedStringArray = []
			for k in SCALES.size():
				var lo := float((e["lo"] as Array)[k])
				var hi := float((e["hi"] as Array)[k])
				parts.append("s%.2f [%+.3f, %+.3f]%s" % [SCALES[k], lo, hi, (" ok" if lo <= 0.0 and hi >= 0.0 else (" MOVE" if lo <= hi else " NO FIT"))])
			t.log_line("  %-15s %-17s %s" % [info["id"], s, "  ".join(parts)])
			if _shift:
				var best: PackedStringArray = []
				for k in SCALES.size():
					var bj := -1
					var bw := -9.0
					for j in SHIFTS.size():
						var w := float((e["hi_sh"] as Array)[j * SCALES.size() + k]) - float((e["lo_sh"] as Array)[j * SCALES.size() + k])
						if w > bw:
							bw = w
							bj = j
					var idx := bj * SCALES.size() + k
					best.append("s%.2f in%+.2f z%+.2f [%+.3f, %+.3f]" % [SCALES[k], SHIFTS[bj][0], SHIFTS[bj][1], float((e["lo_sh"] as Array)[idx]), float((e["hi_sh"] as Array)[idx])])
				t.log_line("      best shift: " + "  ".join(best))


# --- stage / screenshots ------------------------------------------------------------------------

func _ghost(car: Node3D) -> void:
	var mat := StandardMaterial3D.new()
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.albedo_color = Color(0.55, 0.75, 0.95, 0.22)
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	for mi: MeshInstance3D in _cabin_meshes(car):
		mi.material_override = mat
		mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF


func _build_stage() -> void:
	var floor_mesh := MeshInstance3D.new()
	var bm := BoxMesh.new()
	bm.size = Vector3((CARS.size() + VARIANT_CARS.size()) * SPACING + 20.0, 0.2, 30.0)
	floor_mesh.mesh = bm
	var fm := StandardMaterial3D.new()
	fm.albedo_color = Color("#cfc8b8")
	floor_mesh.material_override = fm
	add_child(floor_mesh)
	floor_mesh.global_position = ORIGIN + Vector3((CARS.size() + VARIANT_CARS.size() - 1) * SPACING * 0.5, -0.1, 0.0)
	var sun := DirectionalLight3D.new()
	sun.light_energy = 1.2
	add_child(sun)
	sun.rotation_degrees = Vector3(-50.0, -40.0, 0.0)
	_cam = Camera3D.new()
	_cam.fov = 42.0
	add_child(_cam)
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
		add_child(we)
