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
      var mat = new T.MeshStandardMaterial({ color: 0x7E9AFF, transparent: true, opacity: 0.36, depthWrite: false, roughness: 0.6, metalness: 0 });
      var ghost = C.buildArm(data); ghost.root.traverse(function (o) { if (o.isMesh) { o.material = mat; o.castShadow = false; o.receiveShadow = false; } o.layers.set(world.MAINONLY); });
      ghost.root.position.copy(world.arm.root.position); world.world.add(ghost.root); ghost.root.visible = false;
      var info = C.armOf(C.proj.arm), gtcp = new T.Group();
      if (info.tcp && ghost.links[info.tcp.link]) { gtcp.position.fromArray(info.tcp.xyz); gtcp.rotation.set(info.tcp.rpy[0], info.tcp.rpy[1], info.tcp.rpy[2], 'ZYX'); ghost.links[info.tcp.link].add(gtcp); } else ghost.root.add(gtcp);
      var handle = new T.Object3D(); world.scene.add(handle);
      var gizmos = ['translate', 'rotate'].map(function (mode) {
        var g = new T.TransformControls(world.cam, world.main.domElement); g.attach(handle); g.setMode(mode); g.setSpace('world'); g.setSize(mode === 'translate' ? 0.8 : 1.15); g.visible = false; g.enabled = false; world.scene.add(g);
        // the rings sit outside the arrows so that each can be grabbed; the free-turn ball and the view ring of
        // three.js's rotate handle would lie over the arrows, so they are taken out
        if (mode === 'rotate' && g.children[0] && g.children[0].picker) ['picker', 'gizmo'].forEach(function (part) { var grp = g.children[0][part].rotate; grp.children.filter(function (c) { return c.name === 'XYZE' || c.name === 'E'; }).forEach(function (c) { grp.remove(c); }); });
        g.addEventListener('dragging-changed', function (e) { world.orbit.enabled = !e.value; });
        g.addEventListener('objectChange', function () { pl.target = 'pose'; targetChanged(); });
        return g;
      });
      G = { ghost: ghost, gtcp: gtcp, mat: mat, handle: handle, gizmos: gizmos, line: null, q: null, names: null };
      world.hooks.push(tick);
      if (pl.on) setOn(true);
    });
  }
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
  function targetChanged() { pl.plan = null; clearLine(); if (!pl.anim) pl.status = 'Ready'; pl.evalDirty = true; note(); evaluate(); }
  function evaluate() {
    if (!G || pl.evalBusy || !pl.evalDirty) return; pl.evalBusy = true; pl.evalDirty = false;
    var call = pl.target === 'joints' ? door('door_evaluate_joints', [pl.jointTarget]) : door('door_evaluate_pose', [handlePose(), G.q]);
    call.then(function (r) {
      pl.feasible = !!r.feasible; pl.message = r.feasible ? '' : (r.message || r.status || '');
      if (r.joints) ghostJoints(r.joints.name, r.joints.position);
      if (pl.target === 'joints' && r.tip) setHandle(r.tip);
      G.mat.color.set(pl.feasible ? 0x7E9AFF : 0xF52C54);
    }).catch(function (e) { pl.feasible = null; pl.message = e.message; }).then(function () { pl.evalBusy = false; note(); if (pl.evalDirty) evaluate(); });
  }
  function toCurrent() {
    return door('door_status').then(function (s) {
      pl.door = s; if (!G) return s;
      if (s.joints) ghostJoints(s.joints.name, s.joints.position);
      if (s.tip) setHandle(s.tip); else { W.tcp.getWorldPosition(G.handle.position); W.tcp.getWorldQuaternion(G.handle.quaternion); }
      pl.target = 'pose'; pl.feasible = null; pl.plan = null; clearLine(); pl.evalDirty = true; evaluate(); joints(); return s;
    });
  }
  function setOn(on) {
    pl.on = !!on; clearInterval(statusTimer);
    if (!G) return;
    G.ghost.root.visible = pl.on; showGizmos(pl.on); pl.anim = null; pl.plan = null; clearLine(); pl.status = 'Ready';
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
  function clear() { door('door_clear').catch(function () {}); pl.plan = null; clearLine(); pl.status = 'Ready'; note(); }
  function tick() {
    if (!pl.on || !G) return; showGizmos(true);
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
      r.addEventListener('input', function () { var q = G.q.slice(); q[i] = +r.value; pl.target = 'joints'; pl.jointTarget = q; ghostJoints(G.names, q); targetChanged(); });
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
    else if (v.indexOf('preset:') === 0) { var js = pl.door.presets[v.slice(7)]; if (js) { pl.target = 'joints'; pl.jointTarget = js.position.slice(); ghostJoints(js.name, js.position); targetChanged(); } }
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
    C.proj.poses.push({ name: n, joints: js.position, joint_names: js.name, tip: { x: t.x, y: t.y, z: t.z, roll: t.roll, pitch: t.pitch, yaw: t.yaw } }); $('pose-name').value = ''; $('pose-name').blur();   // keys go back to teleop
    C.saveProject({ poses: C.proj.poses }); renderPoses();
  });
  tulip.onProject = (tulip.onProject || []).concat([function () {
    pl.door = null; renderPoses();
    if (tulip.mods().planner) door('door_status').then(function (s) { pl.door = s; renderPoses(); }).catch(function () {});
  }]);
  tulip.planner = { state: pl, handlePose: handlePose, setHandle: function (p) { setHandle(p); pl.target = 'pose'; targetChanged(); }, ghost: function () { return G; }, go: go };
})();
