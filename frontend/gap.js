/* The gap under the gripper, from the 3D view's "Table gap" button (off by default; the page remembers the choice):
   the drawn arm's lowest point among the gripper's parts, and how far above the table that is. To compare what the
   app believes with a ruler: on 2026-11-27 the real OpenYAM's fingertips met the table 2.2 cm lower than the model
   said, which is how the table's calibrated height came about.
   - The gripper's parts: the link the gripper's joint hangs from and everything on it (its fingers, the planning tip),
     posed from the joint states the view shows: the real arm's encoders on real hardware, the simulator's otherwise.
   - The table: on the real arm, where its calibration measured it (calibration_real.table_z, what the table depth and
     the grasps use); else the bench's top, z 0. On the real arm the gap to z 0 (the model's table) is said too.
   Drawn: a line from the point down to the table, a square of that table under it, and the numbers in a note. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, T = C.T;
  if (!T) return;
  var EVERY_MS = 150, PLATE = 0.30, LINE = 0x3cc8ff, UNDER = 0xff5a4f;
  var W = null, group = null, line = null, foot = null, plate = null, parts = null, last = 0;
  var gap = tulip.gap = { on: false, line: true, lowest: null, table_z: 0, table: 'bench', mm: null, model_mm: null };
  try { gap.on = localStorage.getItem('tulip.gap') === '1'; gap.line = localStorage.getItem('tulip.gap.line') !== '0'; } catch (e) { gap.on = false; gap.line = true; }

  /** The gripper's parts: the meshes under the link its joint hangs from (or the planning tip's link). */
  function gripperParts() {
    var arm = W.arm, info = C.proj ? C.armOf(C.proj.arm) || {} : {}, name = String(info.gripper_asset || info.gripper_joint || '');
    var J = arm.joints[name] || arm.joints[name.split('/').pop()];
    var root = J && arm.links[J.j.parent] ? arm.links[J.j.parent] : W.tcp.parent;
    var out = [];
    if (root) root.traverse(function (o) { if (o.isMesh && o.geometry && o.geometry.attributes.position) out.push(o); });
    return out;
  }
  /** Where the app believes the table is: the real arm's calibrated table, else the bench's (z 0). */
  function table() {
    var p = C.proj, whole = p && (p.whole || p), cam = whole && whole.cameras && whole.cameras[0], cal = cam && cam.calibration_real;
    var z = cal && typeof cal.table_z === 'number' && Math.abs(cal.table_z) <= 0.06 ? cal.table_z : null;
    if (tulip.real === 'real' && z !== null) return { z: z, from: 'calibrated' };
    return { z: 0, from: tulip.real === 'real' ? 'model' : 'bench' };
  }
  var inv = new T.Matrix4(), m = new T.Matrix4(), v = new T.Vector3();
  /** The lowest point of the gripper's parts, in the world frame (z up, metres). */
  function lowest() {
    W.world.updateMatrixWorld(true); inv.copy(W.world.matrixWorld).invert();
    var low = null;
    parts.forEach(function (mesh) {
      m.multiplyMatrices(inv, mesh.matrixWorld);
      var p = mesh.geometry.attributes.position;
      for (var i = 0; i < p.count; i++) {
        v.fromBufferAttribute(p, i).applyMatrix4(m);
        if (!low || v.z < low[2]) low = [v.x, v.y, v.z];
      }
    });
    return low;
  }
  function build() {
    group = new T.Group(); group.visible = false; group.renderOrder = 6;
    var lg = new T.BufferGeometry(); lg.setAttribute('position', new T.Float32BufferAttribute([0, 0, 0, 0, 0, 0], 3));
    line = new T.Line(lg, new T.LineBasicMaterial({ color: LINE, depthTest: false, transparent: true, fog: false, toneMapped: false })); line.renderOrder = 6; group.add(line);
    foot = new T.Mesh(new T.RingGeometry(0.004, 0.006, 32), new T.MeshBasicMaterial({ color: LINE, depthTest: false, transparent: true, side: T.DoubleSide, fog: false, toneMapped: false })); foot.renderOrder = 6; group.add(foot);
    plate = new T.Mesh(new T.PlaneGeometry(PLATE, PLATE), new T.MeshBasicMaterial({ color: LINE, transparent: true, opacity: 0.12, depthWrite: false, side: T.DoubleSide, fog: false, toneMapped: false })); group.add(plate);
    var edge = new T.LineSegments(new T.EdgesGeometry(plate.geometry), new T.LineBasicMaterial({ color: LINE, transparent: true, opacity: 0.5, fog: false, toneMapped: false })); plate.add(edge);
    W.world.add(group);
  }
  function mm(metres) { return Math.round(metres * 1000); }
  function update(now) {
    if (!gap.on || !W || !group) return;
    if (now - last < EVERY_MS) return;
    last = now;
    if (!parts || !parts.length) parts = gripperParts();
    var low = parts.length ? lowest() : null, t = table();
    gap.lowest = low; gap.table_z = t.z; gap.table = t.from;
    if (!low || !W.arm.root.visible) { group.visible = false; gap.mm = gap.model_mm = null; note(); return; }
    gap.mm = mm(low[2] - t.z); gap.model_mm = mm(low[2]);
    var under = low[2] < t.z, col = under ? UNDER : LINE;
    var pos = line.geometry.attributes.position; pos.setXYZ(0, low[0], low[1], low[2]); pos.setXYZ(1, low[0], low[1], t.z); pos.needsUpdate = true; line.geometry.computeBoundingSphere();
    line.material.color.setHex(col); foot.material.color.setHex(col);
    foot.position.set(low[0], low[1], t.z + 0.0005); plate.position.set(low[0], low[1], t.z);
    group.visible = gap.line;   // the number keeps counting with the line hidden
    note();
  }
  /* The note: the number and a few words, then the Line checkbox (the line, its foot and the table's square in the 3D
     view). Built once; only its words change, so the checkbox keeps focus and clicks. Where the table is, and the gap
     to the model's table (z 0), are in its tooltip. */
  var noteBits = null;
  function noteParts() {
    if (noteBits) return noteBits;
    var box = $('gap-note'); if (!box) return null;
    box.innerHTML = '';
    var big = document.createElement('b'), say = document.createElement('span'), lab = document.createElement('label'), box2 = document.createElement('input');
    box2.type = 'checkbox'; box2.id = 'gap-line'; box2.checked = gap.line;
    box2.addEventListener('change', function () { setLine(box2.checked); });
    lab.className = 'gapline'; lab.htmlFor = 'gap-line'; lab.appendChild(box2); lab.appendChild(document.createTextNode(' Line'));
    lab.title = 'Show the line from the lowest point down to the table, and the table under it, in the 3D view';
    box.appendChild(big); box.appendChild(say); box.appendChild(lab);
    noteBits = { box: box, big: big, say: say, line: box2 };
    return noteBits;
  }
  function note() {
    var n = noteParts(); if (!n) return;
    n.box.hidden = !gap.on;
    if (!gap.on) return;
    n.line.checked = gap.line;
    if (gap.mm === null) { n.big.textContent = ''; n.say.textContent = 'Table gap: waiting for the arm.'; delete n.box.dataset.under; n.box.title = ''; return; }
    var where = gap.table === 'calibrated' ? 'the table at z ' + gap.table_z.toFixed(3) + ', as the calibration measured it; to the model\'s table (z 0): ' + gap.model_mm + ' mm'
      : gap.table === 'model' ? "the model's table, z 0 (this camera's calibration has no table height)" : 'the bench, z 0';
    n.big.textContent = gap.mm + ' mm';
    n.say.textContent = gap.mm < 0 ? ': lowest point below the table' : ' from lowest point down to table';
    n.box.title = 'Down to ' + where + '. Lowest point x ' + gap.lowest[0].toFixed(3) + ', y ' + gap.lowest[1].toFixed(3) + ', z ' + gap.lowest[2].toFixed(3) + ' m, from the joint states the view shows.';
    if (gap.mm < 0) n.box.dataset.under = '1'; else delete n.box.dataset.under;
  }
  function setLine(on) {
    gap.line = !!on;
    try { localStorage.setItem('tulip.gap.line', gap.line ? '1' : '0'); } catch (e) { /* the choice is only not remembered */ }
    if (group) group.visible = gap.on && gap.line && gap.mm !== null;
    note();
  }
  gap.setLine = setLine;
  function set(on) {
    gap.on = !!on; last = 0;
    try { localStorage.setItem('tulip.gap', gap.on ? '1' : '0'); } catch (e) { /* the choice is only not remembered */ }
    $('gap-btn').setAttribute('aria-pressed', String(gap.on));
    if (group) group.visible = false;
    note();
  }
  gap.set = set;
  $('gap-btn').addEventListener('click', function () { set(!gap.on); });

  var before = tulip.onWorld;
  tulip.onWorld = function (world) {
    if (before) before(world);
    W = world; parts = null; build();
    world.hooks.push(function () { update(performance.now()); });
  };
  tulip.onProject = (tulip.onProject || []).concat([function () { parts = null; gap.lowest = null; gap.mm = null; note(); }]);
  set(gap.on);
})();
