/* Tulipulation: the Planner tab and the Poses panel. Planning is DimOS's stock planner (ManipulationModule's operator
   facade, reached through the blueprint's JSON door): target evaluation, plan, execute, cancel, clear. Only the
   drawing is ours: a target handle on the gripper, a ghost arm at the target (blue feasible, red infeasible), the
   planned tip path, and the preview animation of the plan DimOS returned. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, rpc = tulip.rpc, T = C.T;
  var W = null, G = null;   // the world, and what the planner drew into it
  var pl = { on: false, feasible: null, plan: null, anim: null, t: 0, status: 'Ready', mode: 'joint', target: 'pose', jointTarget: null, evalBusy: false, evalDirty: false, door: null, message: '' };
  var statusTimer = 0;
  function door(name, args) { return rpc('planner', name, args || []); }

  function setup(world) {
    W = world; G = null; if (!T || !T.TransformControls) return;
    Promise.resolve(C.loadArmData(C.armOf(C.proj.arm).model)).then(function (data) {
      if (W !== world) return;
      // the ghost: one flat translucent tone, nothing of the arm's own materials, no shadows, drawn after the arm and
      // pulled a hair towards the eye so that faces it shares with the arm do not fight
      var mat = new T.MeshBasicMaterial({ color: 0x7E9AFF, transparent: true, opacity: 0.32, depthWrite: false, fog: false, toneMapped: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
      var ghost = C.buildArm(data); ghost.root.traverse(function (o) { if (o.isMesh) { o.material = mat; o.castShadow = false; o.receiveShadow = false; o.renderOrder = 3; } o.layers.set(world.MAINONLY); });
      ghost.root.position.copy(world.arm.root.position); world.world.add(ghost.root); ghost.root.visible = false;
      var info = C.armOf(C.proj.arm), gtcp = new T.Group();
      if (info.tcp && ghost.links[info.tcp.link]) { gtcp.position.fromArray(info.tcp.xyz); gtcp.rotation.set(info.tcp.rpy[0], info.tcp.rpy[1], info.tcp.rpy[2], 'ZYX'); ghost.links[info.tcp.link].add(gtcp); } else ghost.root.add(gtcp);
      var handle = new T.Object3D(); world.scene.add(handle);
      var gizmos = ['translate', 'rotate'].map(function (mode) {
        var g = new T.TransformControls(world.cam, world.main.domElement); g.attach(handle); g.setMode(mode); g.setSpace('world'); g.setSize(mode === 'translate' ? SIZE.translate : SIZE.rotate); g.visible = false; g.enabled = false; world.scene.add(g);
        thick(g, mode);
        // the arrows and the rings are two controls on one target: where both are under the pointer, one takes it
        var hover = g.pointerHover; g.pointerHover = function (pointer) { hover.call(g, pointer); oneTakesIt(pointer); };
        g.addEventListener('dragging-changed', function (e) { world.orbit.enabled = !e.value; dragging = !!e.value; cursor(); });
        g.addEventListener('objectChange', function () { pl.pristine = false; pl.target = 'pose'; targetChanged(); });
        return g;
      });
      G = { ghost: ghost, gtcp: gtcp, mat: mat, handle: handle, gizmos: gizmos, line: null, q: null, names: null };
      world.main.domElement.addEventListener('pointermove', cursor);
      world.hooks.push(tick);
      if (pl.on) setOn(true);
    });
  }
  /* The handle. three.js draws its arrows' shafts and its rings as one-pixel lines (WebGL has no line width) and adds
     squares in yellow, cyan and magenta. Here: shafts and rings are real geometry about 5 px wide, the heads are cones,
     the invisible grab shapes are clearly wider than what is drawn, the rings sit outside the arrows, and the only
     colours are red, green and blue for x, y and z. three.js's own code still does the picking, the highlight of the
     handle under the pointer (it brightens) and the dimming of the others while one is dragged. */
  // The handle has a size in the scene, like everything else in it: a ring's radius is RING_M metres, about the
  // gripper's size, so it grows and shrinks with the zoom. Two bounds on its size on screen: never smaller than
  // MIN_PX (it stays easy to take from far away) and never larger than MAX_SHARE of the view's height.
  // The other numbers are in the handle's own units (a ring's radius is 1 for the rings; the arrows' unit is
  // ARROWS of that, so they end inside the rings). Lines are about 3 px wide at the default view; the invisible
  // grab shapes are several times wider.
  var RING_M = 0.14, MIN_PX = 40, MAX_SHARE = 0.30, ARROWS = 0.76;
  var SIZE = { translate: 0.66, rotate: 0.87 }, SHAFT = 0.035, HEAD = [0.09, 0.24], RING = 0.027, GRAB = { shaft: 0.24, ring: 0.19 };
  // the squares that move the target in a plane: where they sit along both axes of the plane, and how large
  var PLANE = { at: 0.44, side: 0.34, grab: 0.42 };
  // Colours follow DimOS's axes, in which the view is drawn with z up: x red, y green, z blue. three.js's own frame has
  // y up, so its Y handle is DimOS's z (blue) and its Z handle is DimOS's y the other way round (green): the green
  // arrow is turned to point along DimOS's +y. Every arrow points along the plus direction of its axis, always.
  var AXES = { X: [0xE5484D, [0, 0, -Math.PI / 2]], Y: [0x4C7DFF, null], Z: [0x3DA35D, [-Math.PI / 2, 0, 0]] }, dragging = false;
  var DIMOS_AXIS = { X: 'x', Y: 'z', Z: 'y' };
  function baked(geometry, rotation, position) {
    var m = new T.Matrix4(); if (rotation) m.makeRotationFromEuler(new T.Euler(rotation[0], rotation[1], rotation[2]));
    geometry.applyMatrix4(m); if (position) geometry.translate(position[0], position[1], position[2]);
    geometry.computeBoundingBox(); geometry.computeBoundingSphere(); return geometry;
  }
  function thick(g, mode) {
    var parts = g.children[0]; if (!parts || !parts.gizmo || !parts.picker) return;
    // three.js r128 draws the handle in the target's own frame whatever space it is given (its gizmo tests the
    // space the wrong way round) and moves and turns the target in the world's. Drawn and done then differ as soon
    // as the hand is turned: an arrow pulled one way moved the target another, a ring turned it about another
    // axis. The handle is drawn in the world's frame here, the one it acts in.
    var upright = new T.Quaternion();
    Object.defineProperty(parts, 'worldQuaternion', { get: function () { return upright.set(0, 0, 0, 1); }, set: function () {}, configurable: true });
    var see = parts.gizmo[mode], grab = parts.picker[mode], unseen = new T.MeshBasicMaterial({ visible: false, depthTest: false, depthWrite: false, transparent: true, opacity: 0, side: T.DoubleSide });
    function solid(color) { return new T.MeshBasicMaterial({ color: new T.Color(color).convertSRGBToLinear(),   // the renderer writes sRGB: give it the tone meant
       depthTest: false, depthWrite: false, transparent: true, opacity: 0.95, side: T.DoubleSide, fog: false, toneMapped: false }); }
    // everything of three.js's own drawing for the three axes goes, with the plane squares and the free-turn ball
    [see, grab].forEach(function (group) { group.children.slice().forEach(function (c) { if (c.name !== 'XYZ') group.remove(c); }); });
    Object.keys(AXES).forEach(function (axis) {
      var color = AXES[axis][0], turn = AXES[axis][1], mat = solid(color), add = function (group, geometry, material) {
        var mesh = new T.Mesh(geometry, material); mesh.name = axis; mesh.renderOrder = 20; group.add(mesh);
        // three.js mirrors an arrow whose axis points away from the eye, so that it always points at the viewer; an
        // arrow here says which way is plus, so the mirroring is undone before the arrow is placed
        if (mode === 'translate') mesh.updateMatrix = function () { this.scale.set(Math.abs(this.scale.x), Math.abs(this.scale.y), Math.abs(this.scale.z)); T.Mesh.prototype.updateMatrix.call(this); };
        return mesh; };
      if (mode === 'translate') {
        // along +axis from the centre: a shaft, then a cone (a cylinder stands along y: turned onto the axis)
        var along = function (geometry, at) { geometry.translate(0, at, 0); return baked(geometry, turn); };
        add(see, along(new T.CylinderGeometry(SHAFT, SHAFT, 0.62, 12), 0.18 + 0.31), mat);
        add(see, along(new T.CylinderGeometry(0, HEAD[0], HEAD[1], 16), 0.80 + HEAD[1] / 2), mat);
        add(grab, along(new T.CylinderGeometry(GRAB.shaft, GRAB.shaft, 1.0, 8), 0.16 + 0.5), unseen);
      } else {
        // a ring about the axis (a torus lies in the x-y plane, about z)
        var about = axis === 'X' ? [0, Math.PI / 2, 0] : axis === 'Y' ? [Math.PI / 2, 0, 0] : null;
        add(see, baked(new T.TorusGeometry(1, RING, 10, 72), about), mat);
        add(grab, baked(new T.TorusGeometry(1, GRAB.ring, 6, 36), about), unseen);
      }
    });
    if (mode === 'translate') {
      // the centre moves the target freely, in the plane of the screen
      see.children.forEach(function (c) { if (c.name === 'XYZ') { c.material = solid(0xFFFFFF); c.material.opacity = 0.85; c.renderOrder = 20; c.scale.setScalar(1.1); } });
      // a square in each plane moves the target in that plane; its colour is that of the axis it does not move along.
      // three.js puts each square in the quadrant that faces the eye and hides one seen edge-on.
      [['XY', 'Z', null], ['YZ', 'X', [0, Math.PI / 2, 0]], ['XZ', 'Y', [-Math.PI / 2, 0, 0]]].forEach(function (pl3) {
        var name = pl3[0], color = AXES[pl3[1]][0], where = name === 'XY' ? [PLANE.at, PLANE.at, 0] : name === 'YZ' ? [0, PLANE.at, PLANE.at] : [PLANE.at, 0, PLANE.at];
        var fill = solid(color); fill.opacity = 0.22;
        var face = new T.Mesh(baked(new T.PlaneGeometry(PLANE.side, PLANE.side), pl3[2], where), fill); face.name = name; face.renderOrder = 19; see.add(face);
        var edge = new T.LineSegments(new T.EdgesGeometry(baked(new T.PlaneGeometry(PLANE.side, PLANE.side), pl3[2], where)), new T.LineBasicMaterial({ color: new T.Color(color).convertSRGBToLinear(), depthTest: false, depthWrite: false, transparent: true, opacity: 0.9, fog: false, toneMapped: false }));
        edge.name = name; edge.renderOrder = 20; see.add(edge);
        var take = new T.Mesh(baked(new T.PlaneGeometry(PLANE.grab, PLANE.grab), pl3[2], where), unseen); take.name = name; grab.add(take);
      });
    }
    else [see, grab].forEach(function (group) { group.children.slice().forEach(function (c) { if (c.name === 'XYZ') group.remove(c); }); });
    if (mode === 'rotate') turnAlongTheRing(g);
  }
  /* A ring turns the target about its own axis by the angle the pointer sweeps around the handle's centre, in the
     ring's plane: the target follows the pointer along the ring, whichever side of the ring was taken. (three.js
     turns by how far the pointer moved along one fixed screen direction, so on the far side of a ring the target
     turned against the pointer.) Seen nearly edge-on a ring has no plane to sweep in: three.js's way is kept there. */
  function turnAlongTheRing(g) {
    var hover = g.pointerHover, down = g.pointerDown, move = g.pointerMove, ray = new T.Raycaster(), start = null;
    var UNIT = { X: new T.Vector3(1, 0, 0), Y: new T.Vector3(0, 1, 0), Z: new T.Vector3(0, 0, 1) };
    function onPlane(pointer, axis, centre) {
      ray.setFromCamera({ x: pointer.x, y: pointer.y }, W.cam);
      var hit = new T.Vector3(); return ray.ray.intersectPlane(new T.Plane().setFromNormalAndCoplanarPoint(axis, centre), hit) ? hit.sub(centre) : null;
    }
    g.pointerDown = function (pointer) {
      down.call(g, pointer); start = null;
      if (!g.dragging || !g.object || !UNIT[g.axis]) return;
      var centre = g.object.getWorldPosition(new T.Vector3()), axis = UNIT[g.axis].clone(), eye = W.cam.position.clone().sub(centre).normalize();
      if (Math.abs(axis.dot(eye)) < 0.17) return;   // edge-on (under 10 degrees)
      var from = onPlane(pointer, axis, centre); if (!from || from.lengthSq() < 1e-10) return;
      start = { axis: axis, centre: centre, from: from.normalize(), q: g.object.quaternion.clone(), last: 0, total: 0 };
    };
    g.pointerMove = function (pointer) {
      if (!start || !g.dragging || !g.object) return move.call(g, pointer);
      var to = onPlane(pointer, start.axis, start.centre); if (!to || to.lengthSq() < 1e-10) return;
      to.normalize();
      var angle = Math.atan2(new T.Vector3().crossVectors(start.from, to).dot(start.axis), start.from.dot(to));
      // keep counting past half a turn
      var step = angle - start.last; if (step > Math.PI) step -= 2 * Math.PI; else if (step < -Math.PI) step += 2 * Math.PI;
      start.total += step; start.last = angle;
      g.object.quaternion.copy(new T.Quaternion().setFromAxisAngle(start.axis, start.total)).multiply(start.q).normalize();
      g.rotationAngle = start.total;
      g.dispatchEvent({ type: 'change' }); g.dispatchEvent({ type: 'objectChange' });
    };
    var up = g.pointerUp; g.pointerUp = function (pointer) { start = null; up.call(g, pointer); };
    g.pointerHover = hover;
  }
  /** Width on screen, in CSS pixels, of what is drawn: {shaft, head, ring}. */
  function handlePx() {
    if (!G) return null; var h = W.main.domElement.clientHeight, f = Math.min(1.9 * Math.tan(Math.PI * W.cam.fov / 360) / W.cam.zoom, 7) / 7, unit = function (size) { return h / 2 / Math.tan(Math.PI * W.cam.fov / 360) * f * size; };
    return { shaft: +(2 * SHAFT * unit(SIZE.translate)).toFixed(1), head: +(2 * HEAD[0] * unit(SIZE.translate)).toFixed(1), ring: +(2 * RING * unit(SIZE.rotate)).toFixed(1), grab_shaft: +(2 * GRAB.shaft * unit(SIZE.translate)).toFixed(1), grab_ring: +(2 * GRAB.ring * unit(SIZE.rotate)).toFixed(1) };
  }
  /* Arrows and rings cross on screen, and so do the rings among themselves. Where the pointer is within reach of
     more than one, the one whose drawn line is nearest to the pointer on screen takes it, and only that one lights
     up and moves (three.js alone takes the one whose invisible grab shape is nearest to the eye, which is often
     not the one pointed at). The arrows are short and a ring is long, so against a ring an arrow is taken from a
     little further away (ARROW_FIRST px): right on a ring's line the ring still wins. A control that is being
     dragged keeps the pointer. */
  var ARROW_FIRST = 9, pickRay = null;
  function oneTakesIt(pointer) {
    if (!G) return; var a = G.gizmos[0], b = G.gizmos[1];
    if (a.dragging) { b.axis = null; return; } if (b.dragging) { a.axis = null; return; }
    var da = nearest(a, pointer), db = nearest(b, pointer);
    if (a.axis && b.axis) { if (db + ARROW_FIRST < da) a.axis = null; else b.axis = null; }
  }
  // of this control's handles under the pointer, the one drawn nearest to it: sets it, answers its distance in px
  function nearest(g, pointer) {
    if (!g.axis || !g.enabled) return Infinity;
    if (!pickRay) { pickRay = new T.Raycaster(); pickRay.layers.enableAll(); }
    pickRay.setFromCamera({ x: pointer.x, y: pointer.y }, W.cam);
    var names = {}; pickRay.intersectObjects(g.children[0].picker[g.mode].children, true).forEach(function (hit) { if (hit.object.visible && hit.object.name) names[hit.object.name] = true; });
    names[g.axis] = true;
    // Among the arrows' own handles: inside a plane's drawn square the square is taken, unless the pointer is right
    // on an arrow's line (within 2 px); outside the squares an arrow is taken from ARROW_FIRST px further away.
    var inSquare = Object.keys(names).some(function (name) { return name.length === 2 && awayPx(g, name, pointer) === 0; });
    var reach = function (name) { var d = awayPx(g, name, pointer); return g.mode !== 'translate' ? d : name.length === 2 ? d + 2 : name.length === 1 ? d - (inSquare ? 0 : ARROW_FIRST) : d; };
    var best = g.axis, away = reach(g.axis);
    Object.keys(names).forEach(function (name) { var d = reach(name); if (d < away - 0.5) { away = d; best = name; } });
    away = awayPx(g, best, pointer);
    if (best !== g.axis) g.axis = best;
    return away;
  }
  function awayPx(g, axis, pointer) {
    var rect = W.main.domElement.getBoundingClientRect(), centre = G.handle.getWorldPosition(new T.Vector3());
    var px = function (v) { var p = v.clone().project(W.cam); return [(p.x + 1) / 2 * rect.width, (1 - p.y) / 2 * rect.height]; };
    var at = [(pointer.x + 1) / 2 * rect.width, (1 - pointer.y) / 2 * rect.height], mesh = g.children[0].gizmo[g.mode].children[0], size = mesh ? mesh.getWorldScale(new T.Vector3()).x : 1;
    var toSegment = function (p, q) { var dx = q[0] - p[0], dy = q[1] - p[1], l = dx * dx + dy * dy, t = l ? Math.max(0, Math.min(1, ((at[0] - p[0]) * dx + (at[1] - p[1]) * dy) / l)) : 0; return Math.hypot(at[0] - p[0] - t * dx, at[1] - p[1] - t * dy); };
    if (axis.length === 2) {   // a plane's square: how far outside it the pointer is (0 inside)
      var face = null; g.children[0].gizmo[g.mode].children.forEach(function (c) { if (c.name === axis && c.isMesh) face = c; });
      if (!face) return Infinity;
      // inside the square as drawn: within its inscribed circle on screen (the nearest of its four edge mid-points)
      var bb = face.geometry.boundingBox, c3 = bb.getCenter(new T.Vector3()), mid = px(face.localToWorld(c3.clone())), inner = Infinity;
      ['x', 'y', 'z'].forEach(function (k) { if (bb.max[k] - bb.min[k] < 1e-6) return; [bb.min[k], bb.max[k]].forEach(function (v) { var e = c3.clone(); e[k] = v; var q = px(face.localToWorld(e)); inner = Math.min(inner, Math.hypot(q[0] - mid[0], q[1] - mid[1])); }); });
      return Math.max(0, Math.hypot(at[0] - mid[0], at[1] - mid[1]) - inner);
    }
    if (axis.length !== 1) { var c = px(centre); return Math.hypot(at[0] - c[0], at[1] - c[1]); }   // the ball in the middle
    var n = axis === 'X' ? new T.Vector3(1, 0, 0) : axis === 'Y' ? new T.Vector3(0, 1, 0) : new T.Vector3(0, 0, 1);
    if (g.mode === 'translate') { if (axis === 'Z') n.negate(); return toSegment(px(centre.clone().add(n.clone().multiplyScalar(0.18 * size))), px(centre.clone().add(n.clone().multiplyScalar(1.1 * size)))); }
    var u = new T.Vector3(1, 0, 0); if (Math.abs(n.dot(u)) > 0.9) u.set(0, 1, 0); u.sub(n.clone().multiplyScalar(n.dot(u))).normalize(); var v = new T.Vector3().crossVectors(n, u), best = Infinity, last = null;
    for (var k = 0; k <= 48; k++) { var t = k / 48 * Math.PI * 2, p = px(centre.clone().add(u.clone().multiplyScalar(size * Math.cos(t))).add(v.clone().multiplyScalar(size * Math.sin(t)))); if (last) best = Math.min(best, toSegment(last, p)); last = p; }
    return best;
  }
  function cursor() { if (!G || !W) return; var over = pl.on && G.gizmos.some(function (g) { return g.enabled && g.axis; }); W.main.domElement.style.cursor = dragging ? 'grabbing' : over ? 'grab' : ''; }
  function showGizmos(on) { if (G) G.gizmos.forEach(function (g) { g.visible = on; g.enabled = on && !pl.anim && !C.agentBusy && !C.estop && !C.replay; }); }
  // the handle lives in the view's frame (y up); DimOS's world frame is the `world` group inside it (z up)
  function handlePose() {
    var p = W.world.worldToLocal(G.handle.position.clone()), q = W.world.quaternion.clone().invert().multiply(G.handle.quaternion);
    return { position: [p.x, p.y, p.z], orientation: [q.x, q.y, q.z, q.w] };
  }
  function setHandle(pose) {
    G.handle.position.set(pose.position[0], pose.position[1], pose.position[2]); W.world.localToWorld(G.handle.position);
    G.handle.quaternion.copy(W.world.quaternion).multiply(new T.Quaternion(pose.orientation[0], pose.orientation[1], pose.orientation[2], pose.orientation[3]));
  }
  function assetJoint(arm, name) { return arm.joints[name] ? name : name.split('/').pop(); }
  function ghostJoints(names, positions) { G.names = names; G.q = positions.slice(); for (var i = 0; i < names.length; i++) G.ghost.setQ(assetJoint(G.ghost, names[i]), positions[i]); }
  function clearLine() { if (G && G.line) { W.scene.remove(G.line); G.line.geometry.dispose(); G.line = null; } }
  function note() { ui(); }
  function targetChanged() { pl.moves = (pl.moves || 0) + 1; pl.plan = null; clearLine(); if (!pl.anim) pl.status = 'Ready'; pl.evalDirty = true; note(); evaluate(); }
  function evaluate() {
    if (!G || pl.evalBusy || !pl.evalDirty) return; pl.evalBusy = true; pl.evalDirty = false;
    var call = pl.target === 'joints' ? door('door_evaluate_joints', [pl.jointTarget]) : door('door_evaluate_pose', [handlePose(), G.q]);
    var asked = pl.pristine;
    call.then(function (r) {
      pl.feasible = !!r.feasible; pl.message = r.feasible ? '' : (r.message || r.status || ''); pl.why = r.feasible ? '' : (r.why || '');
      // a target that is the arm's own pose keeps the arm's own joints: another solution of the inverse kinematics
      // for the same pose would draw the ghost somewhere else
      if (r.joints && !asked && !pl.pristine) ghostJoints(r.joints.name, r.joints.position);
      if (pl.target === 'joints' && r.tip) setHandle(r.tip);
      G.mat.color.set(pl.feasible ? 0x7E9AFF : 0xF52C54);
    }).catch(function (e) { pl.feasible = null; pl.message = e.message; pl.why = ''; }).then(function () { pl.evalBusy = false; note(); if (pl.evalDirty) evaluate(); });
  }
  function toCurrent() {
    var asked = pl.moves || 0;
    return door('door_status').then(function (s) {
      pl.door = s; if (!G) return s;
      // the target was moved while DimOS was being asked where the arm is (a Clear, then at once a drag): it stays where it was put
      if ((pl.moves || 0) !== asked) return s;
      if (s.joints) ghostJoints(s.joints.name, s.joints.position);
      if (s.tip) setHandle(s.tip); else { W.tcp.getWorldPosition(G.handle.position); W.tcp.getWorldQuaternion(G.handle.quaternion); }
      pl.target = 'pose'; pl.pristine = true; pl.feasible = null; pl.plan = null; clearLine(); pl.evalDirty = true; evaluate(); joints(); return s;
    });
  }
  function setOn(on) {
    pl.on = !!on; clearInterval(statusTimer);
    if (!G) return;
    G.ghost.root.visible = false; showGizmos(pl.on); pl.anim = null; pl.plan = null; clearLine(); pl.status = 'Ready'; pl.pristine = true; if (!pl.on) W.main.domElement.style.cursor = '';
    if (pl.on) { toCurrent().catch(function (e) { pl.status = 'The planner did not answer: ' + e.message; note(); }); statusTimer = setInterval(pollStatus, 1000); }
    note();
  }
  function pollStatus() {
    if (!pl.on || !tulip.mods().planner) return;
    door('door_status').then(function (s) {
      pl.door = s;
      if (pl.anim === 'exec' && s.state !== 'EXECUTING') { pl.anim = null; pl.plan = null; clearLine(); pl.status = s.error ? 'Failed: ' + s.error : 'Ready'; toCurrent(); }
      note();
    }).catch(function () {});
  }
  function plan() {
    if (!G || pl.anim || !pl.feasible) return; pl.status = 'Planning'; clearLine(); pl.plan = null; note();
    var call = pl.target === 'joints' ? door('door_plan_joints', [pl.jointTarget]) : door('door_plan_pose', [handlePose(), pl.mode]);
    call.then(function (r) {
      if (!r.ok) { pl.status = 'No plan: ' + (r.message || 'the planner found none'); note(); return; }
      pl.plan = r;
      // the tip's path along the plan, from the plan's own joint waypoints
      var keep = G.q ? G.q.slice() : null, names = r.joint_names, pts = [], v = new T.Vector3();
      r.path.forEach(function (q) { ghostJoints(names, q); G.ghost.root.updateMatrixWorld(true); G.gtcp.getWorldPosition(v); pts.push(v.x, v.y, v.z); });
      ghostJoints(names, r.path[r.path.length - 1]);
      var g = new T.BufferGeometry(); g.setAttribute('position', new T.Float32BufferAttribute(pts, 3));
      G.line = new T.Line(g, new T.LineBasicMaterial({ color: 0x7E9AFF })); G.line.layers.set(W.MAINONLY); W.scene.add(G.line);
      pl.status = 'Planned'; note();
    }).catch(function (e) { pl.status = 'Planning failed: ' + e.message; note(); });
  }
  function preview() { if (!pl.plan || pl.anim) return; pl.anim = 'preview'; pl.t = 0; pl.last = performance.now(); pl.status = 'Previewing'; note(); }
  function execute() {
    if (!pl.plan || pl.anim || C.replay || C.estop) return; pl.anim = 'exec'; pl.status = 'Executing'; note();
    door('door_execute').then(function (r) { if (!r.ok) { pl.anim = null; pl.status = 'Not executed: ' + r.message; note(); } }).catch(function (e) { pl.anim = null; pl.status = 'Execute failed: ' + e.message; note(); });
  }
  function cancel() {
    door('door_cancel').catch(function () {}); if (pl.anim === 'preview' && pl.plan) ghostJoints(pl.plan.joint_names, pl.plan.path[pl.plan.path.length - 1]);
    if (pl.anim === 'exec') { pl.plan = null; clearLine(); }
    pl.anim = null; pl.status = pl.plan ? 'Planned' : 'Ready'; note();
  }
  function clear() { door('door_clear').catch(function () {}); pl.plan = null; clearLine(); pl.status = 'Ready'; note(); if (pl.on && !pl.anim) toCurrent().catch(function () {}); }
  /** How far the ghost's joints are from the joints the real arm is drawn with (the largest difference, radians). */
  function apart() {
    var d = W.drawnJoints(); if (!d || !G.q || !G.names) return 0;
    var worst = 0; for (var i = 0; i < G.names.length; i++) { var k = d.name.indexOf(G.names[i]); if (k >= 0) worst = Math.max(worst, Math.abs(d.position[k] - G.q[i])); }
    return worst;
  }
  /* The handle's size for this frame: RING_M metres in the scene, within the two bounds on screen. three.js sizes
     its controls for a constant size on screen (its factor); the size given here cancels that. */
  var sizeAt = new T.Vector3();
  function sizeHandle() {
    var h = W.main.domElement.clientHeight || 1, tanHalf = Math.tan(Math.PI * W.cam.fov / 360);
    var d = G.handle.getWorldPosition(sizeAt).distanceTo(W.cam.position) || 1;
    var pxPerM = h / (2 * d * tanHalf) * (W.cam.zoom || 1);
    var px = Math.max(MIN_PX, Math.min(MAX_SHARE * h, RING_M * pxPerM));
    var rot = 7 * (px / pxPerM) / (d * Math.min(1.9 * tanHalf / (W.cam.zoom || 1), 7));
    if (Math.abs(rot - SIZE.rotate) > 1e-4 * rot) { SIZE.rotate = rot; SIZE.translate = rot * ARROWS; G.gizmos[0].setSize(SIZE.translate); G.gizmos[1].setSize(SIZE.rotate); }
    pl.handle = { ring_px: px, ring_m: px / pxPerM, bound: px <= MIN_PX + 0.01 ? 'smallest' : px >= MAX_SHARE * h - 0.01 ? 'largest' : '' };
  }
  function tick() {
    if (!G) return;
    if (!pl.on) { if (G.ghost.root.visible) G.ghost.root.visible = false; return; }
    showGizmos(true);
    // until the target is moved it is the arm's own pose: the handle rides on the hand and the ghost has the arm's joints
    if (pl.pristine && !pl.anim && !dragging && G.names) {
      var d = W.drawnJoints();
      if (d) { var q = G.names.map(function (n, i) { var k = d.name.indexOf(n); return k >= 0 ? d.position[k] : G.q[i]; }); ghostJoints(G.names, q); }
      W.arm.root.updateMatrixWorld(true); W.tcp.getWorldPosition(G.handle.position); W.tcp.getWorldQuaternion(G.handle.quaternion);
    }
    sizeHandle();
    // the ghost is drawn only where it is somewhere else than the arm
    G.ghost.root.visible = apart() > 0.012;
    pl.ghostShown = G.ghost.root.visible;
    if (pl.anim === 'preview' && pl.plan) {
      var now = performance.now(); pl.t += (now - pl.last) / 1000; pl.last = now;
      var path = pl.plan.path, f = Math.min(1, pl.t / 3), x = f * (path.length - 1), i0 = Math.floor(x), a = path[i0], b = path[Math.min(path.length - 1, i0 + 1)], w = x - i0;
      ghostJoints(pl.plan.joint_names, a.map(function (v, k) { return v + (b[k] - v) * w; })); pl.previewed = f;
      if (f >= 1) { pl.anim = null; pl.status = 'Planned'; note(); }
    }
  }
  function ui() {
    var busy = !!pl.anim || pl.status === 'Planning';
    $('pl-state').textContent = pl.status; $('pl-feas').textContent = pl.feasible === null ? 'unknown' : pl.feasible ? 'feasible' : 'infeasible'; $('pl-feas').title = pl.message || '';
    $('pl-why').hidden = pl.feasible !== false || !pl.why; $('pl-why').textContent = pl.why || '';   // an infeasible target says why, in words
    $('pl-plan').disabled = !pl.feasible || busy; $('pl-preview').disabled = !pl.plan || busy; $('pl-exec').disabled = !pl.plan || busy || C.estop || C.replay;
    if (G && G.q) document.querySelectorAll('#pl-joints input').forEach(function (r, i) { if (document.activeElement !== r && G.q[i] != null) r.value = G.q[i]; });
  }
  function joints() {
    var box = $('pl-joints'); if (!W || !G || !G.names) return;
    if (box.dataset.arm === C.proj.arm && box.children.length === G.names.length) { ui(); return; }
    box.innerHTML = ''; box.dataset.arm = C.proj.arm;
    G.names.forEach(function (name, i) {
      var J = W.arm.joints[assetJoint(W.arm, name)], lim = J ? [J.j.lower, J.j.upper] : [-3.14, 3.14];
      var row = el('div', 'vrow'), lab = el('label', 'muted', name.split('/').pop()), r = document.createElement('input');
      r.type = 'range'; r.min = lim[0]; r.max = lim[1]; r.step = 0.01; r.id = 'pl-j' + i; lab.htmlFor = r.id; r.value = G.q[i];
      r.addEventListener('input', function () { var q = G.q.slice(); q[i] = +r.value; pl.pristine = false; pl.target = 'joints'; pl.jointTarget = q; ghostJoints(G.names, q); targetChanged(); });
      row.appendChild(lab); row.appendChild(r); box.appendChild(row);
    });
  }
  function presets() {
    var sel = $('pl-preset'); while (sel.options.length > 2) sel.remove(2);
    Object.keys((pl.door && pl.door.presets) || {}).forEach(function (k) { var o = document.createElement('option'); o.value = 'preset:' + k; o.textContent = k; sel.appendChild(o); });
  }
  $('pl-preset').addEventListener('focus', presets); $('pl-preset').addEventListener('pointerdown', presets);
  $('pl-preset').addEventListener('change', function () {
    var v = $('pl-preset').value; $('pl-preset').selectedIndex = 0; if (!G) return;
    if (v === 'Current') toCurrent();
    else if (v.indexOf('preset:') === 0) { var js = pl.door.presets[v.slice(7)]; if (js) { pl.pristine = false; pl.target = 'joints'; pl.jointTarget = js.position.slice(); ghostJoints(js.name, js.position); targetChanged(); } }
  });
  $('pl-speed').addEventListener('input', function () { var v = +$('pl-speed').value; $('pl-speed-v').textContent = v.toFixed(2); door('door_set_speed', [v]).catch(function () {}); });
  $('pl-mode').addEventListener('change', function () { pl.mode = $('pl-mode').value === 'cart' ? 'cartesian' : 'joint'; clear(); });
  $('pl-plan').addEventListener('click', plan); $('pl-preview').addEventListener('click', preview); $('pl-exec').addEventListener('click', execute);
  $('pl-cancel').addEventListener('click', cancel); $('pl-clear').addEventListener('click', clear);
  tulip.onTab = function (t) { setOn(t === 'gz'); if (t === 'gz') presets(); };
  tulip.onWorld = setup;

  /* ───────── saved poses: joint positions under a name; Go plans and executes through the same planner ───────── */
  var going = false;
  function armJoints() { var out = { name: [], position: [] }, g = C.armOf(C.proj.arm).gripper_joint; Object.keys(C.live.joints).forEach(function (k) { if (k !== g) { out.name.push(k); out.position.push(C.live.joints[k]); } }); return out; }
  function go(pose, button) {
    if (going || C.blocked() || C.agentBusy) return Promise.resolve(false);
    going = true; if (button) button.textContent = '…'; tulip.poseGo = { name: pose.name, state: 'planning' };
    return door('door_plan_joints', [pose.joints]).then(function (r) {
      if (!r.ok) throw new Error(r.message || 'no plan'); tulip.poseGo.state = 'executing'; return door('door_execute');
    }).then(function (r) { if (!r.ok) throw new Error(r.message); tulip.poseGo.state = 'sent'; return true; })
      .catch(function (e) { tulip.poseGo.state = 'failed: ' + e.message; C.notify('Poses', 'Could not go to ' + pose.name + ': ' + e.message); return false; })
      .then(function (ok) { going = false; if (button) button.textContent = 'Go'; return ok; });
  }
  function renderPoses() {
    var list = $('pose-list'); list.innerHTML = ''; if (!C.proj) return;
    var home = pl.door && pl.door.presets && pl.door.presets.home;
    var ps = [{ name: 'Home', fixed: true, joints: home ? home.position : null, tip: null }].concat(C.proj.poses || []); $('poses-sub').textContent = ps.length + ' saved';
    ps.forEach(function (p) {
      var r = el('div', 'prow2'), l = el('div', ''); l.style.minWidth = '0'; r.dataset.pose = p.name; l.appendChild(el('div', '', p.name));
      l.appendChild(el('div', 'meta', p.tip ? 'x ' + p.tip.x.toFixed(2) + ' y ' + p.tip.y.toFixed(2) + ' z ' + p.tip.z.toFixed(2) + ' · ' + Math.round(p.tip.roll) + '° ' + Math.round(p.tip.pitch) + '° ' + Math.round(p.tip.yaw) + '°' : p.fixed ? 'the arm\'s home pose' : ''));
      r.appendChild(l); var b = el('button', 'btn', 'Go'); b.style.height = '24px'; b.disabled = !p.joints; b.addEventListener('click', function () { go(p, b); }); r.appendChild(b);
      var x = el('button', 'ib'); x.innerHTML = C.ICON.x; x.setAttribute('aria-label', 'Delete ' + p.name); x.disabled = !!p.fixed; x.addEventListener('click', function () { C.proj.poses.splice(C.proj.poses.indexOf(p), 1); C.saveProject({ poses: C.proj.poses }); renderPoses(); }); r.appendChild(x);
      list.appendChild(r);
    });
  }
  $('pose-form').addEventListener('submit', function (e) {
    e.preventDefault(); if (!C.proj || !tulip.world()) return;
    var js = armJoints(); if (!js.name.length) return;
    var n = $('pose-name').value.trim() || 'Pose ' + (C.proj.poses.length + 1), t = tulip.world().tcpPose();
    // a name is used once (as for the agent's save_current_pose): an existing pose is not overwritten from here
    var k = function (s) { return String(s).toLowerCase().replace(/[\s_-]+/g, ' ').trim(); };
    if (k(n) === 'home' || C.proj.poses.some(function (p) { return k(p.name) === k(n); })) { C.notify('Poses', 'A pose called \u2018' + n + '\u2019 is already saved. Delete it first, or choose another name.'); return; }
    C.proj.poses.push({ name: n, joints: js.position, joint_names: js.name, tip: { x: t.x, y: t.y, z: t.z, roll: t.roll, pitch: t.pitch, yaw: t.yaw } }); $('pose-name').value = ''; $('pose-name').blur();   // keys go back to teleop
    C.saveProject({ poses: C.proj.poses }); renderPoses();
  });
  /* The project's poses, read again from the app's server (the agent saved one): the panel shows it at once. */
  tulip.reloadPoses = function () { if (!C.proj) return Promise.resolve(); var id = C.proj.id; return tulip.api.get('projects/' + id).then(function (p) { if (C.proj && C.proj.id === id && p) { C.proj.poses = p.poses || []; renderPoses(); } }).catch(function () {}); };
  tulip.onProject = (tulip.onProject || []).concat([function () {
    pl.door = null; renderPoses();
    if (tulip.mods().planner) door('door_status').then(function (s) { pl.door = s; renderPoses(); }).catch(function () {});
  }]);
  tulip.planner = { state: pl, handlePose: handlePose, setHandle: function (p) { pl.pristine = false; setHandle(p); pl.target = 'pose'; targetChanged(); }, ghost: function () { return G; }, go: go, handlePx: handlePx, apart: function () { return G ? apart() : null; }, sizes: SIZE, axes: DIMOS_AXIS, thick: thick, awayPx: function (i, axis, pointer) { return awayPx(G.gizmos[i], axis, pointer); } };
})();
