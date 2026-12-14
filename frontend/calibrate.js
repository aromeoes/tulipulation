/* Tulipulation: camera calibration against the arm. In simulation: the scene's tag on the bench, the arm visits
   several poses that see it (a camera on the gripper) or the camera looks at it once (a fixed camera), and the app
   shows the camera's pose and its error. On the real arm (2026-11-24): a printed chessboard the person lays on the
   table; a first look from where the arm already is (nothing moves until the whole board is seen); then the views
   are chosen around the board's measured place, and each one is a planner move the person starts ("Next view"),
   with E-STOP in reach and Stop at any time; then the result, a pass or a fail with its reason, and "Use this
   calibration", which stores it with the project for the next start. The solver is the blueprint's
   HandEyeCalibration module; the moves go through DimOS's planner at its normal speed. Until a project's cameras
   are calibrated its blueprint has no pick skills, and the agent panel says so. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, rpc = tulip.rpc;
  var run = 0, state = null;
  var T = C.T;
  /* Views of the tag for a camera on the gripper. Joint poses around the home pose are tried on the arm's model in the
     page: one is kept if, with the camera where the project believes it is (its mount, or an earlier calibration), the
     tag would be well inside the picture. From those, the ones whose viewing directions differ most are visited: the
     solver needs views that are tilted and rolled against each other, not only shifted. */
  /* `lens`: the camera's lens is measured from the same views (a USB camera): more views, and the board's place in the
     picture spread too (the lens's distortion shows towards the edges and corners). */
  function views(tag, handFromCamera, home, names, real, lens) {
    var G = tulip.planner.ghost(), W = tulip.world(), found = [], rnd = 12345;
    function random() { rnd = (rnd * 1103515245 + 12345) & 0x7fffffff; return rnd / 0x7fffffff; }
    var keep = G.q ? G.q.slice() : null, keepNames = G.names, tagV = new T.Vector3().fromArray(tag), m = new T.Matrix4(), inv = new T.Matrix4(), p = new T.Vector3();
    var lim = names.map(function (n) { var J = G.ghost.joints[n] || G.ghost.joints[n.split('/').pop()]; return J ? [J.j.lower, J.j.upper] : [-3, 3]; });
    var far = [], worldInv = new T.Matrix4().copy(W.world.matrixWorld).invert(), lp = new T.Vector3();
    // on the real arm no link may come near the table: the links low at the first look (the base) are left out of this
    function heights() { var out = {}; for (var n in G.ghost.links) { lp.setFromMatrixPosition(G.ghost.links[n].matrixWorld).applyMatrix4(worldInv); out[n] = lp.z; } return out; }
    var low = {};
    if (real) { names.forEach(function (n, j) { G.ghost.setQ(G.ghost.joints[n] ? n : n.split('/').pop(), home[j]); }); G.ghost.root.updateMatrixWorld(true); var h0 = heights(); for (var n0 in h0) if (h0[n0] < 0.08) low[n0] = true; }
    for (var k = 0; k < 8000; k++) {
      // the same reach around the first look on the real arm as in simulation: on 2026-11-24 views within half a radian
      // of it (all 44 to 50 cm from the board, turned little) left the camera's place on the hand uncertain by 2 cm
      var q = home.map(function (v, j) { var span = j === 0 ? 0.9 : j >= home.length - 3 ? 0.7 : 0.8; return Math.min(lim[j][1] - 0.05, Math.max(lim[j][0] + 0.05, v + (random() * 2 - 1) * span)); });
      names.forEach(function (n, j) { G.ghost.setQ(G.ghost.joints[n] ? n : n.split('/').pop(), q[j]); });
      G.ghost.root.updateMatrixWorld(true);
      m.copy(W.world.matrixWorld).invert().multiply(G.gtcp.matrixWorld).multiply(handFromCamera);   // world <- camera optical
      p.copy(tagV).applyMatrix4(inv.copy(m).invert());                                           // the tag in the camera
      var e = m.elements, down = -e[10];                                                          // how much the camera looks down
      if (p.z < 0.25 || p.z > 0.6 || down < 0.45) continue;
      if (real ? !real.inside(inv) : Math.abs(p.x / p.z) > 0.42 || Math.abs(p.y / p.z) > 0.30) continue;   // the whole board in the picture, with a margin
      if (new T.Vector3().setFromMatrixPosition(m).z < 0.18) continue;                            // keep the camera off the table
      if (real) { var hs = heights(), near = false; for (var ln in hs) if (!low[ln] && hs[ln] < 0.05) { near = true; break; } if (near) continue; }
      (p.z < 0.42 || real ? found : far).push({ q: q, z: new T.Vector3(e[8], e[9], e[10]), x: new T.Vector3(e[0], e[1], e[2]), d: p.z, uv: [p.x / p.z, p.y / p.z] });   // near views first: the tag is small
    }
    if (found.length < 30) found = found.concat(far);
    if (keep) keepNames.forEach(function (n, j) { G.ghost.setQ(G.ghost.joints[n] ? n : n.split('/').pop(), keep[j]); });
    // greedy: each next view is the one furthest (in viewing direction and roll) from those already chosen
    var chosen = [];
    while (chosen.length < (real ? (lens ? 15 : 12) : 18) && found.length) {
      var best = -1, bestD = -1;
      found.forEach(function (f, idx) {
        var dmin = chosen.length ? Math.min.apply(null, chosen.map(function (c) { return Math.acos(Math.min(1, f.z.dot(c.z))) + Math.acos(Math.min(1, Math.abs(f.x.dot(c.x)))) * 0.7 + (real ? Math.abs(f.d - c.d) * 3 : 0) + (lens ? Math.hypot(f.uv[0] - c.uv[0], f.uv[1] - c.uv[1]) * 4 : 0); })) : real ? -f.d : 1 - Math.abs(f.q[0] - home[0]);   // on the real arm: near and far views as well, the nearest first
        if (dmin > bestD) { bestD = dmin; best = idx; }
      });
      chosen.push(found.splice(best, 1)[0]);
    }
    if (!real) return chosen;
    // on the real arm: visited in the order that keeps each move short, from where the arm is
    var order = [], at = home;
    while (chosen.length) {
      var near = 0, nearD = 1e9;
      chosen.forEach(function (c, idx) { var d = Math.max.apply(null, c.q.map(function (v, j) { return Math.abs(v - at[j]); })); if (d < nearD) { nearD = d; near = idx; } });
      at = chosen[near].q; order.push(chosen.splice(near, 1)[0]);
    }
    return order;
  }
  /* The test a pose's camera must pass on the real arm: every outer corner of the board inside the picture with a
     margin of 7 percent, from the board's place measured at the first look. */
  function boardTest(look, worldFromBoard) {
    var K = look.intrinsics, outline = (look.outline || []).map(function (c) { return new T.Vector3().fromArray(c).applyMatrix4(worldFromBoard); }), q = new T.Vector3();
    var mx = K.width * 0.07, my = K.height * 0.07;
    // a measured fisheye bends the corners towards the middle (OpenCV's equidistant model); a pinhole would put them
    // too far out and turn good views down
    var fish = look.lens_model === 'equidistant' && look.lens_distortion ? look.lens_distortion : null;
    // the parts of the picture the whole board was seen in during the lens step: the gripper hides the others
    var usable = null, grid = look.grid || [6, 4];
    if (look.usable_cells && look.usable_cells.length) { usable = {}; look.usable_cells.forEach(function (c) { usable[c[0] + ',' + c[1]] = true; }); }
    function project(p) {
      var a = p.x / p.z, b = p.y / p.z;
      if (fish) {
        var r = Math.hypot(a, b), th = Math.atan(r), t2 = th * th;
        var thd = th * (1 + fish[0] * t2 + fish[1] * t2 * t2 + fish[2] * t2 * t2 * t2 + fish[3] * t2 * t2 * t2 * t2), s = r > 1e-9 ? thd / r : 1;
        a *= s; b *= s;
      }
      return [K.fx * a + K.cx, K.fy * b + K.cy];
    }
    return {
      corners: outline,
      inside: function (cameraFromWorld) {
        for (var n = 0; n < outline.length; n++) {
          q.copy(outline[n]).applyMatrix4(cameraFromWorld); if (q.z < 0.05) return false;
          var uv = project(q), u = uv[0], v = uv[1];
          if (u < mx || u > K.width - mx || v < my || v > K.height - my) return false;
          if (usable && !usable[Math.min(grid[0] - 1, Math.floor(u / K.width * grid[0])) + ',' + Math.min(grid[1] - 1, Math.floor(v / K.height * grid[1]))]) return false;
        }
        return true;
      },
    };
  }
  function m4(rows) { var m = new T.Matrix4(); m.set.apply(m, [].concat.apply([], rows)); return m; }
  function cam(i) { return C.proj.cameras[i]; }
  // a calibration made on the simulated bench says nothing about the real camera, and the other way round: each
  // is kept with the camera (calibration, calibration_real) and counts only where it was made
  function calibrated(i) { var c = cam(i); if (!c) return false; var k = tulip.real ? c.calibration_real : c.calibration; return !!(k && k.ok && (k.pass !== false || k.rough)); }
  function rough(i) { var c = cam(i), k = c && c.calibration_real; return !!(tulip.real && k && k.ok && k.rough); }
  function real() { return !!tulip.real; }
  /* The calibration target: on the real arm a printed chessboard by default (the owner's: 10 x 7 squares, so 9 x 6
     inner corners, squares measured at 24 mm), in simulation the bench's tag. A project setting. */
  function target() {
    var t = C.proj && C.proj.calibration_target;
    if (!real()) return { type: 'apriltag' };
    return t && t.type === 'chessboard' ? { type: 'chessboard', inner: t.inner || [9, 6], square_m: t.square_m || 0.024 } : t && t.type === 'apriltag' ? { type: 'apriltag' } : { type: 'chessboard', inner: [9, 6], square_m: 0.024 };
  }
  function shownTarget() { var t = target(); $('calib-t-type').value = t.type; $('calib-t-a').value = (t.inner || [9, 6])[0]; $('calib-t-b').value = (t.inner || [9, 6])[1]; $('calib-t-sq').value = ((t.square_m || 0.024) * 1000).toFixed(1); $('calib-t-board').hidden = t.type !== 'chessboard'; }
  function typedTarget() {
    if ($('calib-t-type').value !== 'chessboard') return { type: 'apriltag' };
    var a = parseInt($('calib-t-a').value, 10), b = parseInt($('calib-t-b').value, 10), mm = parseFloat(String($('calib-t-sq').value).replace(',', '.'));
    if (!(a >= 2 && b >= 2 && a !== b)) throw new Error('The board needs two different numbers of inner corners, such as 9 x 6 (count the corners where four squares meet, not the squares).');
    if (!(mm >= 5 && mm <= 200)) throw new Error('The square edge is in millimetres, between 5 and 200.');
    return { type: 'chessboard', inner: [Math.max(a, b), Math.min(a, b)], square_m: Math.round(mm * 100) / 100000 };
  }
  tulip.calibrated = function () { return !!C.proj && C.proj.cameras.every(function (c, i) { return calibrated(i); }); };
  function badge() {
    if (!C.proj) return;
    for (var i = 0; i < 4; i++) {
      var b = $('calb' + i); if (!b) continue; var c = cam(i); b.hidden = !c; if (!c) continue;
      b.disabled = false;
      if (tulip.real) {
        var k = c.calibration_real;
        b.textContent = kitUsed(i) ? 'Kit calibration' : rough(i) ? 'Roughly calibrated' : calibrated(i) ? 'Calibrated' : 'Not calibrated'; b.classList.toggle('pri', !calibrated(i)); delete b.dataset.mount;
        b.title = kitUsed(i) ? 'Placed with ' + ((k.kit && k.kit.maker) || 'the maker') + '\'s published numbers for the kit\'s camera (' + ((k.kit && k.kit.lens) || '') + ' lens), not measured on this arm. Press to calibrate with a chessboard instead' : rough(i) ? 'Roughly calibrated on this arm ' + new Date(k.date * 1000).toLocaleString() + ': the views disagreed by ' + k.error_mm + ' mm (' + (k.reprojection_px == null ? '' : k.reprojection_px + ' px, ') + k.samples + ' views), so picks may miss by about that much. Press to calibrate again' : calibrated(i) ? 'Calibrated on this arm ' + new Date(k.date * 1000).toLocaleString() + ', error ' + k.error_mm + ' mm. Press to calibrate again' : kitFor(i) ? 'Press to place it: with the kit\'s published numbers (nothing moves) or with a printed chessboard. Until then the agent names what is in the picture, without positions' : tulip.cameraOnly ? 'In Camera only the camera is not on a moving arm: the steps can be rehearsed, but the result cannot pass' : 'A real camera is never placed by its mount. Press to calibrate it against this arm with a printed chessboard: until then the agent names what is in the picture, without positions';
        continue;
      }
      var mount = !calibrated(i) && !!C.proj.trust_mount; b.textContent = calibrated(i) ? 'Calibrated' : mount ? 'Pose from mount (simulation)' : 'Not calibrated'; b.classList.toggle('pri', !calibrated(i) && !mount); if (mount) b.dataset.mount = '1'; else delete b.dataset.mount;
      b.title = calibrated(i) ? 'Calibrated ' + new Date(c.calibration.date * 1000).toLocaleString() + ', error ' + c.calibration.error_mm + ' mm. Press to calibrate again' : (mount ? 'In simulation the camera is where its mount says: the agent sees with that pose. Press to calibrate against the arm instead; the result then replaces it' : 'This camera is not calibrated against the arm yet. Until it is, the agent can say what is in the picture but not where it is, and cannot pick or place. Press to calibrate');
    }
    // the agent's sight: the scan, pick and place skills are in the run only with a camera, and only once it is calibrated
    // a real camera's place is never taken from its mount
    var none = !C.proj.cameras.length, need = none || (!tulip.calibrated() && (!C.proj.trust_mount || !!tulip.real)), first = -1;
    for (var k = 0; k < C.proj.cameras.length; k++) if (!calibrated(k) && first < 0) first = k;
    // Camera only: no notice here (the band says the mode; the agent knows it has no arm and says so when asked)
    $('calib-need').hidden = !need || !tulip.mods().agent || !!tulip.cameraOnly;
    var which = String($('camt' + Math.max(0, first)).dataset.full || $('camt' + Math.max(0, first)).textContent).toLowerCase(), picture = !!tulip.mods().scene && !tulip.mods().pick;
    $('calib-need-txt').textContent = none ? 'The agent cannot see: this project has no camera. Seeing needs one.' : picture ? 'The agent sees what is in the picture, but not where: calibrate the ' + which + ' to pick and place.' : 'The agent cannot see yet: calibrate the ' + which + ' first.';
    $('calib-need-go').hidden = none;
    tulip.sight = { sees: !!tulip.mods().pick, cameras: C.proj.cameras.length, calibrated: !need, why: none ? 'This project has no camera' : need ? 'Calibrate the camera first' : '' };
    if (tulip.agentChips) tulip.agentChips();
  }
  function line(text, cls) { var d = el('div', cls || '', text); $('calib-log').appendChild(d); $('calib-log').scrollTop = 1e6; return d; }
  function waitJoints(target, seconds) {
    // Arrived = the planner is no longer executing and the arm has stopped moving, near the target. A real arm settles
    // a few hundredths of a radian off its command under gravity, so an exact match never comes; the capture reads the
    // hand's measured pose at the picture's time, so where it settles is what counts, not the commanded joints.
    var t0 = performance.now(), last = null;
    return (function poll() {
      return rpc('planner', 'door_status').then(function (s) {
        var q = s.joints.position, off = Math.max.apply(null, q.map(function (v, k) { return Math.abs(v - target[k]); }));
        var still = last && Math.max.apply(null, q.map(function (v, k) { return Math.abs(v - last[k]); })) < 0.002; last = q.slice();
        if (s.state !== 'EXECUTING' && (off < 0.02 || (still && off < 0.15))) return true;
        if (performance.now() - t0 > seconds * 1000) return false;
        return C.wait(300).then(poll);
      });
    })();
  }
  function moveTo(q) {
    return rpc('planner', 'door_plan_joints', [q]).then(function (p) { if (!p.ok) return false; return rpc('planner', 'door_execute').then(function (r) { return r.ok ? waitJoints(q, 40) : false; }); });
  }
  function shownResult(result, grip) {
    $('calib-result').hidden = false; var m = result.mount;
    $('calib-pose').textContent = m ? (grip ? 'On the gripper: ' : 'On the table: ') + m.fwd + ' cm ahead, ' + m.left + ' cm left, ' + m.up + ' cm above · tilt ' + m.tilt + '°, pan ' + m.pan + '°, roll ' + m.roll + '°' : 'x ' + result.translation_xyz.map(function (v) { return (v * 100).toFixed(1); }).join(' cm, ') + ' cm from the ' + (grip ? 'fingertips' : 'arm\'s base');
    $('calib-err').textContent = result.error_mm.toFixed(1) + ' mm over ' + result.samples + ' views' + (result.reprojection_px != null ? ', ' + result.reprojection_px.toFixed(1) + ' px' : '') + (result.dropped ? ' (' + result.dropped + ' left out)' : '');
    if (result.lens) $('calib-err').textContent += ' · lens measured: ' + result.lens.rms_px.toFixed(2) + ' px, focal ' + Math.round(result.lens.fx) + ' px';
    var v = $('calib-verdict'); v.hidden = result.pass == null; v.className = 'calib-verdict ' + (result.pass === false ? 'fail' : 'pass');
    v.textContent = (result.pass === false ? 'Fails: ' : 'Passes: ') + (result.why || '');
  }
  /* ---- on the real arm: first look, then one view per press ---- */
  function realButtons() {
    var s = state || {}, moving = !!s.moving, n = s.views ? s.views.length : 0;
    $('calib-stop').hidden = !moving;
    var go = $('calib-go');
    go.disabled = moving || !!s.solving || !!s.planning || C.blocked();
    go.textContent = moving ? 'Moving to view ' + s.k + ' of ' + n + '…' : s.planning ? 'Planning the next views…' : !s.look ? 'First look' : s.k < n ? (automatic() && s.k > 0 ? 'Continue from view ' : 'Next view (') + (s.k + 1) + ' of ' + n + (automatic() && s.k > 0 ? '' : ')') : 'Solve';
    $('calib-solve').hidden = !s.look || moving || s.k >= n || s.samples < (s.minViews || 6);
    $('calib-solve').textContent = 'Solve with ' + s.samples + ' views';
    $('calib-solve').disabled = !!s.solving;
    // the target is fixed once the first look found it; how the views are visited may change at any time
    $('calib-target').querySelectorAll('input,select').forEach(function (x) { x.disabled = !!s.look && x.id !== 'calib-t-steps'; });
  }
  /* How the views are visited on the real arm: one after the other by themselves (the default), or one per press of
     Next view. Kept in this browser. Stop or E-STOP halts the automatic round; Continue goes on from there. */
  var STEPS_KEY = 'tulipulation.calibration.steps';
  function automatic() { return $('calib-t-steps').value !== 'manual'; }
  try { var kept = window.localStorage.getItem(STEPS_KEY); if (kept === 'manual' || kept === 'auto') $('calib-t-steps').value = kept; } catch (e) { /* no storage: automatic */ }
  $('calib-t-steps').addEventListener('change', function () {
    try { window.localStorage.setItem(STEPS_KEY, $('calib-t-steps').value); } catch (e) { /* not kept */ }
    realButtons();
  });
  /* After a view (taken or skipped): the next one by itself in the automatic round, unless it was stopped, the arm is
     held (E-STOP), or the round is over (then the solve). */
  function afterView(i, mine) {
    var s = state; if (!s || mine !== run) return;
    if (s.k >= s.views.length) { if (s.stage === 1) stageTwo(i, mine); else solveReal(i); return; }
    if (automatic() && !C.blocked()) setTimeout(function () { if (mine === run && state === s && !s.moving) nextView(i); }, 300);
  }
  /* Stage 1 of a two-stage round: small moves of the wrist around the first look (about 13 to 20 degrees, a turn
     about the approach too), so the board stays in the picture whatever the camera's true place on the hand. */
  var SMALL_MOVES = [[0, 0, 0, 0.22, 0, 0.35], [0, 0, 0, -0.22, 0, -0.35], [0, 0, 0, 0, 0.25, 0], [0.12, 0, 0, 0, -0.25, 0]];
  var STAGE_TWO_VIEWS = 8;
  function smallMoves(here) { return SMALL_MOVES.map(function (d) { return { q: here.map(function (v, j) { return v + (d[j] || 0); }) }; }); }
  /* Stage 2: the camera's place from the views so far (calibration_estimate), the board's place again from it, and
     the other views planned around the board as for any camera, now with the measured lens and that place. */
  function stageTwo(i, mine) {
    var s = state; s.stage = 2; s.planning = true; realButtons();
    line('Stage 1 done: estimating where the camera sits on the hand…');
    rpc('calibration', 'calibration_estimate', [i]).then(function (est) {
      if (mine !== run || state !== s) return;
      s.planning = false;
      if (!est.ok) { line('No first estimate (' + est.message + '): solving with the views taken.', 'bad'); solveReal(i); return; }
      var hc = new T.Matrix4().compose(new T.Vector3().fromArray(est.translation_xyz), new T.Quaternion().fromArray(est.rotation_xyzw), new T.Vector3(1, 1, 1));
      var wb = m4(s.look.world_T_hand).multiply(hc).multiply(m4(s.look.camera_T_target));
      var centre = new T.Vector3().setFromMatrixPosition(wb);
      if (s.look.outline) { centre = s.look.outline.reduce(function (a, c) { return a.add(new T.Vector3().fromArray(c)); }, new T.Vector3()).multiplyScalar(1 / s.look.outline.length).applyMatrix4(wb); }
      var more = views(centre.toArray(), hc, s.here, s.names, boardTest(s.look, wb), false).slice(0, STAGE_TWO_VIEWS);
      var t = est.translation_xyz;
      line('First estimate from ' + est.samples + ' views: the camera sits ' + Math.round(Math.hypot(t[0], t[1], t[2]) * 100) + ' cm from the gripper tip. Stage 2: ' + more.length + ' views planned from it.');
      if (!more.length) { solveReal(i); return; }
      s.views = s.views.concat(more); realButtons();
      if (automatic() && !C.blocked()) nextView(i);
    }).catch(function (e) { if (mine !== run) return; s.planning = false; line('The first estimate failed: ' + e.message, 'bad'); realButtons(); });
  }
  function firstLook(i) {
    var mine = ++run, t;
    try { t = typedTarget(); } catch (e) { line(e.message, 'bad'); return; }
    state = { camera: i, samples: 0, result: null, running: true, look: null, views: null, k: 0, target: t }; tulip.calibration = state;
    $('calib-log').innerHTML = ''; $('calib-result').hidden = true; $('calib-use').hidden = true; $('calib-saved').hidden = true; $('calib-rough').hidden = true; $('calib-rough-say').hidden = true;
    var saved = JSON.stringify(C.proj.calibration_target || null) === JSON.stringify(t) ? Promise.resolve() : C.saveProject({ calibration_target: t }).then(function () { C.proj.calibration_target = t; });
    line('Looking for the ' + (t.type === 'chessboard' ? t.inner[0] + ' x ' + t.inner[1] + ' chessboard' : 'tag') + ' from where the arm is now…');
    realButtons(); $('calib-go').disabled = true;
    saved.then(function () { return rpc('calibration', 'calibration_reset', [i]); }).then(function () {
      return Promise.all([rpc('calibration', 'calibration_look', [i, t]), rpc('cameraposes', 'camera_poses'), rpc('planner', 'door_status')]);
    }).then(function (r) {
      if (mine !== run) return;
      var look = r[0], pose = r[1].filter(function (p) { return p.parent !== 'world'; })[0], st = r[2];
      state.running = false;
      if (!look.ok) { line(look.message + '. Move the arm (jog or Planner) until the whole board is in the camera\'s picture, then press First look again.', 'bad'); realButtons(); return; }
      var hc = new T.Matrix4().compose(new T.Vector3().fromArray(pose.translation_xyz), new T.Quaternion().fromArray(pose.rotation_xyzw), new T.Vector3(1, 1, 1));
      // the board's place in the world: from this look and the camera's mount estimate (the views only need it roughly)
      var wb = m4(look.world_T_hand).multiply(hc).multiply(m4(look.camera_T_target));
      var centre = new T.Vector3().setFromMatrixPosition(wb);
      if (look.outline) { centre = look.outline.reduce(function (a, c) { return a.add(new T.Vector3().fromArray(c)); }, new T.Vector3()).multiplyScalar(1 / look.outline.length).applyMatrix4(wb); }
      var here = st.joints.position.slice(), names = st.joints.name || (st.presets.home && st.presets.home.name);
      // with the lens measured in step 1, the round has two stages: small moves first, which keep the board in view
      // whatever the camera's true place on the hand, and from them a first estimate of that place (stageTwo)
      var twoStage = !!look.lens_measured;
      var chosen = twoStage ? smallMoves(here) : views(centre.toArray(), hc, here, names, boardTest(look, wb), !!look.measures_lens);
      state.look = look; state.board = wb; state.views = chosen; state.k = 0; state.minViews = look.min_views || 6;
      state.stage = twoStage ? 1 : 0; state.here = here; state.names = names;
      line('Board found, ' + Math.round(look.distance_m * 100) + ' cm from the camera' + (look.lens_scale ? ' (from where it lies on the table: the lens is not measured yet)' : '') + '. '
        + (twoStage ? 'Stage 1: ' + chosen.length + ' small moves of the wrist around here, to measure roughly where the camera sits on the hand; the other views are planned from that.' : chosen.length + ' views chosen around it.')
        + (look.measures_lens ? ' This camera\'s lens is measured from the same views first (at least ' + state.minViews + ' are needed), then its place on the hand.' : ''));
      if (!chosen.length) { line('No view around the board passes the safety rules (camera at least 18 cm above the table, looking down, board 25 to 60 cm away and wholly in the picture). Move the board nearer the middle of the arm\'s reach and press First look again.', 'bad'); state.look = null; realButtons(); return; }
      // the first look is the first sample: the arm has not moved
      return rpc('calibration', 'calibration_capture', [i, t]).then(function (c) {
        if (c.ok) { state.samples = c.samples; line('View 0 (where the arm was): board seen (' + c.samples + ' view)'); }
        line(automatic()
          ? 'The arm now goes through the views by itself, one move at a time through DimOS\'s planner, and solves at the end. Stop halts it where it is, and Continue goes on from there; the E-STOP in the top bar stays in reach.'
          : 'Each press of Next view moves the arm to one view through DimOS\'s planner. Stop halts a move; the E-STOP in the top bar stays in reach.');
        realButtons();
        if (automatic() && mine === run) afterView(i, mine);
      });
    }).catch(function (e) { if (mine !== run) return; state.running = false; line('The first look failed: ' + e.message, 'bad'); realButtons(); });
  }
  function nextView(i) {
    var s = state; if (!s || !s.views || s.k >= s.views.length || s.moving || C.blocked()) return;
    var mine = run, v = s.views[s.k], n = ++s.k, row = line('View ' + n + ': moving…');
    s.moving = true; realButtons();
    moveTo(v.q).then(function (ok) {
      if (mine !== run) return;
      if (!ok) {
        s.moving = false; row.textContent = 'View ' + n + ': ' + (C.blocked() ? 'stopped' : 'the planner found no way there, or the move did not finish') + ', skipped'; realButtons();
        if (!C.blocked()) afterView(i, mine);   // the automatic round goes on with the next view; a held arm stops it
        return;
      }
      return C.wait(900).then(function () { return rpc('calibration', 'calibration_capture', [i, s.target]); }).then(function (c) {
        if (mine !== run) return;
        s.moving = false;
        if (c.ok) { s.samples = c.samples; row.textContent = 'View ' + n + ': board seen at ' + (c.distance_m * 100).toFixed(0) + ' cm (' + c.samples + ' views)'; }
        else row.textContent = 'View ' + n + ': ' + c.message + ', skipped';
        realButtons();
        afterView(i, mine);
      });
    }).catch(function (e) { if (mine !== run) return; s.moving = false; row.textContent = 'View ' + n + ': ' + e.message; realButtons(); });
  }
  function stopMove() {
    run++; if (state) { state.moving = false; }
    rpc('planner', 'door_cancel').catch(function () {});
    line('Stopped. The arm stays where it is; ' + (automatic() ? 'Continue' : 'Next view') + ' goes on from here.');
    realButtons();
  }
  function solveReal(i) {
    var s = state, mine = run; if (!s || s.solving) return; s.solving = true; realButtons();
    line('Solving from ' + s.samples + ' views…');
    rpc('calibration', 'calibration_solve', [i]).then(function (r) {
      if (mine !== run) return; s.solving = false; s.result = r;
      if (!r.ok) { line('Calibration failed: ' + (r.why || r.message), 'bad'); realButtons(); return; }
      shownResult(r, true);
      if (r.pass === false) line('Not good enough to use: ' + r.why, 'bad');
      // a fail can still be used, knowingly: never the default button, with what it means
      var roughOk = r.pass === false && !tulip.cameraOnly && r.samples >= 6;
      $('calib-rough').hidden = !roughOk; $('calib-rough-say').hidden = !roughOk;
      if (roughOk) $('calib-rough-say').textContent = 'Rough: the views disagree by ' + r.error_mm.toFixed(0) + ' mm; picks may miss by about that much.';
      if (tulip.cameraOnly && r.pass !== false) { r.pass = false; r.why = 'In Camera only the camera is not on the arm: this was a rehearsal.'; shownResult(r, true); }
      $('calib-use').hidden = r.pass === false;
      realButtons(); $('calib-go').hidden = true;
    }).catch(function (e) { s.solving = false; line('Solving failed: ' + e.message, 'bad'); realButtons(); });
  }
  function start(i) {
    if (tulip.calibDemo) tulip.calibDemo.hide();   // the demo is shown only before the calibration starts
    if (real()) { var s = state; if (!s || !s.look) firstLook(i); else if (s.k < s.views.length) nextView(i); else solveReal(i); return; }
    var mine = ++run, c = cam(i), grip = c.mount.parent === 'gripper';
    state = { camera: i, samples: 0, result: null, running: true }; tulip.calibration = state;
    $('calib-go').disabled = true; $('calib-use').hidden = true; $('calib-log').innerHTML = ''; $('calib-result').hidden = true;
    var done = function (result) {
      if (mine !== run) return; state.running = false; state.result = result; $('calib-go').disabled = false; $('calib-go').textContent = 'Run again';
      if (!result || !result.ok) { line('Calibration failed: ' + ((result && result.message) || 'not enough views of the tag'), 'bad'); return; }
      shownResult(result, grip);
      $('calib-use').hidden = false;
    };
    if (!grip) { line('Looking at the tag…'); rpc('calibration', 'calibration_fixed', [i]).then(done).catch(function (e) { done({ ok: false, message: e.message }); }); return; }
    var tag = (tulip.scene && tulip.scene.tag.position) || [0.17, -0.21, 0.001];
    rpc('calibration', 'calibration_reset', [i]).then(function () { return Promise.all([rpc('cameraposes', 'camera_poses'), rpc('planner', 'door_status')]); }).then(function (r) {
      var pose = r[0].filter(function (p) { return p.parent !== 'world'; })[0], st = r[1];
      var hc = new T.Matrix4().compose(new T.Vector3().fromArray(pose.translation_xyz), new T.Quaternion().fromArray(pose.rotation_xyzw), new T.Vector3(1, 1, 1));
      var all = views(tag, hc, st.presets.home.position, st.presets.home.name), k = 0;
      line(all.length + ' views of the tag chosen');
      function next() {
        if (mine !== run) return;
        if (k >= all.length || state.samples >= 12) return rpc('calibration', 'calibration_solve', [i]).then(done);
        var v = all[k++], row = line('View ' + k + ': moving…');
        return moveTo(v.q).then(function (ok) {
          if (!ok) { row.textContent = 'View ' + k + ': the arm could not go there, skipped'; return next(); }
          return C.wait(900).then(function () { return rpc('calibration', 'calibration_capture', [i]); }).then(function (c) {
            if (c.ok) { state.samples = c.samples; row.textContent = 'View ' + k + ': tag seen at ' + (c.distance_m * 100).toFixed(0) + ' cm (' + c.samples + ' views)'; }
            else row.textContent = 'View ' + k + ': ' + c.message + ', skipped';
            return next();
          });
        });
      }
      return next();
    }).catch(function (e) { done({ ok: false, message: e.message }); });
  }
  /* ---- the lens step: a camera whose lens is not known (a USB camera, hand_eye.py estimate_lens). The arm stays
     still; the person moves the board under the camera. Each look that finds the whole board held still in a new
     spot is a shot (lens_view); at `wanted` shots the lens is measured by itself, or with Measure the lens from the
     least needed. Then step 2, the round of the arm, measures where the camera sits on the hand. */
  var lens = { on: false, camera: 0, timer: 0, busy: false, solving: false, least: 10, wanted: 15, shots: 0, armRun: 0, arming: false, thenRound: false, note: '' };
  var LENS_SAY = {
    none: 'No whole board in the picture: all of its corners must be seen, clear of the gripper.',
    moving: 'Board seen: hold it still.',
    shot: 'Shot taken. Now move it to a new spot, or tilt it.',
    'seen before': 'This spot is taken already: move the board somewhere new (the corners and edges of the picture too), or tilt it.',
  };
  function lensSay(text, kind) { var e = $('calib-lens-state'); e.textContent = text || ''; e.dataset.state = kind || ''; }
  /* Who moves for the lens shots: the arm, turning the camera around the board lying on the table (the default: no
     hands needed), or the person, moving the board under the still camera. Kept in this browser. */
  var WHO_KEY = 'tulipulation.calibration.lens-who';
  try { var who = window.localStorage.getItem(WHO_KEY); if (who === 'arm' || who === 'hand') $('calib-lens-who').value = who; } catch (e) { /* no storage: the arm */ }
  // in Camera only no arm is connected: the drawn arm cannot move the real camera, so the board is moved by hand
  function byArm() { return !tulip.cameraOnly && $('calib-lens-who').value !== 'hand'; }
  function lensMode() {
    var arm = byArm(), going = !!lens.armRun && lens.arming;
    $('calib-lens-say').textContent = arm
      ? 'Step 1 of 2, the lens. Lay the chessboard flat on the table where the camera sees all of it (Planner, Calibration start). The arm then turns the camera around it in small moves, and every look that sees the whole board held still in a new place is a shot. Keep clear of the arm; the E-STOP in the top bar stays in reach.'
      : 'Step 1 of 2, the lens. The arm stays still. Hold the chessboard under the camera, flat and still, until it counts a shot; then move it to a new spot or tilt it. Cover the whole picture, its corners and edges too, and keep the board clear of the gripper.';
    $('calib-lens-arm').hidden = !arm || going; $('calib-lens-stop').hidden = !going; $('calib-lens-who').disabled = going || !!tulip.cameraOnly;
    if (tulip.cameraOnly) $('calib-lens-who').value = 'hand';
  }
  $('calib-lens-who').addEventListener('change', function () { lens.note = ''; try { window.localStorage.setItem(WHO_KEY, $('calib-lens-who').value); } catch (e) { /* not kept */ } lensMode(); });
  /* The arm's moves for the lens shots, around where the board is seen: the wrist (joints 4 to 6) and the base (joint 1),
     small first, so the board crosses the picture and turns in it. The shoulder and elbow stay. Each move goes through
     DimOS's planner; one it refuses, or after which the board is not seen whole, is passed over. */
  var LENS_ARM_MOVES = [
    [0, 0, 0, 0.18, 0, 0], [0, 0, 0, -0.18, 0, 0], [0, 0, 0, 0, 0.25, 0], [0, 0, 0, 0, -0.25, 0],
    [0, 0, 0, 0.18, 0.25, 0.6], [0, 0, 0, 0.18, -0.25, -0.6], [0, 0, 0, -0.18, 0.25, -0.6], [0, 0, 0, -0.18, -0.25, 0.6],
    [0, 0, 0, 0.35, 0, 0.3], [0, 0, 0, -0.35, 0, -0.3], [0, 0, 0, 0, 0.45, 0.3], [0, 0, 0, 0, -0.45, -0.3],
    [0.2, 0, 0, 0.18, 0, 0], [-0.2, 0, 0, 0.18, 0, 0], [0.2, 0, 0, -0.18, 0.3, 0], [-0.2, 0, 0, -0.18, -0.3, 0],
    [0, 0, 0, 0.35, 0.35, 0.8], [0, 0, 0, 0.35, -0.35, -0.8], [0, 0, 0, -0.35, 0.35, -0.8], [0, 0, 0, -0.35, -0.35, 0.8],
    [0, 0, 0, 0, 0, 1.0], [0, 0, 0, 0, 0, -1.0], [0.3, 0, 0, 0, 0.4, 0], [-0.3, 0, 0, 0, -0.4, 0],
  ];
  function lensArm() {
    if (!lens.on || lens.arming || C.blocked()) return;
    var mine = ++lens.armRun; lens.arming = true; lens.note = ''; lensMode();
    if (tulip.calibDemo) tulip.calibDemo.hide();   // the calibration has started: the arm moves
    rpc('planner', 'door_status').then(function (st) {
      var start = st.joints.position.slice(), k = 0;
      lensSay('The arm turns the camera around the board, one small move at a time…');
      function settleShot(before) {   // the live looks take the shot once the arm has stopped: wait for it a moment
        var t0 = performance.now();
        return (function wait() { return C.wait(250).then(function () { return lens.shots > before || performance.now() - t0 > 2600 ? null : wait(); }); })();
      }
      function next() {
        if (mine !== lens.armRun || !lens.on) return null;
        if (C.blocked()) { lens.note = 'Held by the E-STOP: the arm stays where it is.'; return done(false); }
        if (lens.shots >= lens.wanted || k >= LENS_ARM_MOVES.length) return back();
        var d = LENS_ARM_MOVES[k++], q = start.map(function (v, j) { return v + (d[j] || 0); }), before = lens.shots;
        return moveTo(q).then(function (ok) { if (mine !== lens.armRun) return null; return ok ? C.wait(400).then(function () { return settleShot(before); }).then(next) : next(); });
      }
      function back() { lensSay('Back to where the arm started…'); return moveTo(start).then(function () { return done(true); }); }
      function done(finished) {
        if (mine !== lens.armRun) return;
        lens.arming = false; lensMode();
        if (!finished) return;
        if (lens.shots >= lens.least) { lens.thenRound = automatic(); lensSolve(); }
        else lens.note = 'Only ' + lens.shots + ' shots of the ' + lens.least + ' needed: the board left the picture, or the views were too alike. Put the board nearer the middle of the picture (move the arm with the Planner) and let the arm try again, or move the board by hand.';
      }
      return next();
    }).catch(function (e) { if (mine !== lens.armRun) return; lens.arming = false; lensMode(); lensSay('The arm could not go on: ' + e.message, 'bad'); });
  }
  $('calib-lens-arm').addEventListener('click', lensArm);
  $('calib-lens-stop').addEventListener('click', function () { lens.armRun++; lens.arming = false; rpc('planner', 'door_cancel').catch(function () {}); lensMode(); lensSay('Stopped. The arm stays where it is.'); });
  function lensShow(v) {
    lens.shots = v.shots;
    if (v.shots > 0 && tulip.calibDemo) tulip.calibDemo.hide();   // the calibration has started: a shot is in
    // a message about the arm's round (not enough shots, held by the E-STOP) stays until the person does something
    if (lens.note && !lens.arming) { $('calib-lens-count').textContent = 'Shots ' + v.shots + ' of ' + lens.wanted; $('calib-lens-cover').textContent = 'Covered ' + Math.round((v.coverage || 0) * 100) + ' %'; lensSay(lens.note, 'bad'); lensButtonsOnly(v); return; }
    $('calib-lens-count').textContent = 'Shots ' + v.shots + ' of ' + lens.wanted;
    $('calib-lens-cover').textContent = 'Covered ' + Math.round((v.coverage || 0) * 100) + ' %';
    lensSay(LENS_SAY[v.took ? 'shot' : v.state], v.took ? 'shot' : '');
    lensButtonsOnly(v);
  }
  function lensButtonsOnly(v) {
    var go = $('calib-lens-go'); go.disabled = v.shots < lens.least || lens.solving;
    go.textContent = v.shots < lens.least ? 'Measure the lens (from ' + lens.least + ' shots)' : 'Measure the lens (' + v.shots + ' shots)';
  }
  function lensStart(i, status) {
    lens.on = true; lens.camera = i; lens.least = status.least || 10; lens.wanted = status.wanted || 15; lens.solving = false;
    var c = cam(i);
    $('calib-say').textContent = 'Two steps: first the lens, with the arm still and the board in your hands; then the camera\'s place on the hand, with the board on the table and the arm moving.';
    $('calib-lens').hidden = false; $('calib-go').hidden = true; $('calib-lens-pic').removeAttribute('src');
    $('calib-lens-saved').hidden = !(c.calibration_real && c.calibration_real.lens);
    lens.arming = false; lens.thenRound = false; lens.note = ''; lensMode();
    lensShow({ shots: status.shots || 0, coverage: 0, state: 'none' });
    lensTick();
  }
  function lensStop() {
    if (lens.arming) rpc('planner', 'door_cancel').catch(function () {});   // an arm round in progress stops where it is
    lens.on = false; lens.armRun++; lens.arming = false; clearTimeout(lens.timer); $('calib-lens').hidden = true;
  }
  function lensTick() {
    clearTimeout(lens.timer);
    if (!lens.on || $('calib').hidden) return;
    if (lens.busy || lens.solving || document.hidden) { lens.timer = setTimeout(lensTick, 400); return; }
    var t; try { t = typedTarget(); } catch (e) { lensSay(e.message, 'bad'); lens.timer = setTimeout(lensTick, 1000); return; }
    lens.busy = true;
    rpc('calibration', 'lens_view', [lens.camera, t]).then(function (v) {
      lens.busy = false; if (!lens.on) return;
      if (!v.ok) lensSay(v.message, 'bad');
      else {
        if (v.picture) $('calib-lens-pic').src = v.picture;
        lensShow(v);
        if (v.shots >= lens.wanted && !lens.solving) { lensSolve(); return; }   // enough shots: measured by itself
      }
      lens.timer = setTimeout(lensTick, 300);
    }).catch(function (e) { lens.busy = false; lensSay('The camera did not answer: ' + e.message, 'bad'); lens.timer = setTimeout(lensTick, 1500); });
  }
  function lensSolve() {
    lens.solving = true; $('calib-lens-go').disabled = true; lensSay('Measuring the lens…');
    rpc('calibration', 'lens_solve', [lens.camera]).then(lensDone).catch(function (e) { lens.solving = false; lensSay('Measuring failed: ' + e.message, 'bad'); lensTick(); });
  }
  function lensDone(r) {
    var i = lens.camera; lens.solving = false;
    if (!r.ok || !r.pass) { lensSay((r.why || 'The lens could not be measured.') + ' Start over, or add shots.', 'bad'); lensTick(); return; }
    lensStop(); $('calib-go').hidden = false;
    $('calib-say').textContent = 'Step 2 of 2, the camera on the hand: lay the board flat on the table, move the arm so the whole board is in the picture (Planner, Calibration start), and press First look. The arm then goes through its views in two stages.';
    line('Step 1 done: ' + r.why + (r.lens && r.lens.fx ? ' Focal length ' + Math.round(r.lens.fx) + ' px.' : ''));
    realButtons();
    // the arm took the shots with the board on the table, in the automatic way: step 2 goes on from here by itself
    if (lens.thenRound && automatic()) { lens.thenRound = false; line('Step 2 starts by itself: the board is where the arm just looked at it.'); setTimeout(function () { if (!$('calib').hidden) start(i); }, 600); return; }
    if (tulip.calibDemo) tulip.calibDemo.show(i);   // what the arm is about to do
  }
  $('calib-lens-go').addEventListener('click', function () { if (lens.on && !lens.solving) lensSolve(); });
  $('calib-lens-over').addEventListener('click', function () {
    if (!lens.on) return; lens.note = '';
    rpc('calibration', 'lens_reset', [lens.camera]).then(function () { $('calib-lens-pic').removeAttribute('src'); lensShow({ shots: 0, coverage: 0, state: 'none' }); });
  });
  $('calib-lens-saved').addEventListener('click', function () {
    if (!lens.on || lens.solving) return; lens.solving = true;
    rpc('calibration', 'lens_use_reported', [lens.camera]).then(lensDone).catch(function (e) { lens.solving = false; lensSay(e.message, 'bad'); });
  });
  /* A kit's own camera (the OpenYAM's USB camera on its gripper, as its maker builds it): the server offers the maker's
     published numbers (kit_camera) as the first way to place it, the chessboard as the second. Real arm only: in
     simulation the camera is where its mount says. */
  function kitFor(i) { var c = cam(i); return !!(real() && C.proj.kit_camera && c && c.type === 'uvc' && c.mount && c.mount.parent === 'gripper'); }
  function kitUsed(i) { var c = cam(i), k = c && c.calibration_real; return !!(k && k.ok && k.source === 'kit'); }
  function allCams() { return (C.proj.whole || C.proj).cameras.map(function (c) { return { type: c.type, mount: c.mount, calibration: c.calibration || null, calibration_real: c.calibration_real || null }; }); }
  /* Which of the maker's lenses this camera has, from its live picture: the fisheye's round picture leaves the four
     corners black, the other two fill the frame. null when the picture cannot say (no frame yet, or no black
     corners: the pseudo-fisheye and the standard lens look alike), and the person is asked. */
  function kitLensSeen(i) {
    var cv = $('camcv' + i);
    if (!cv || !cv.width || !cv.height || !(tulip.live && tulip.live.images[i] > 0)) return null;
    try {
      var g = cv.getContext('2d'), s = Math.max(8, Math.round(cv.width * 0.03)), dark = 0;
      [[0, 0], [cv.width - s, 0], [0, cv.height - s], [cv.width - s, cv.height - s]].forEach(function (p) {
        var d = g.getImageData(p[0], p[1], s, s).data, sum = 0;
        for (var k = 0; k < d.length; k += 4) sum += 0.299 * d[k] + 0.587 * d[k + 1] + 0.114 * d[k + 2];
        if (sum / (d.length / 4) < 24) dark++;
      });
      return dark === 4 ? 'fisheye' : null;
    } catch (e) { return null; }
  }
  function kitChoice(i) {
    var kit = C.proj.kit_camera, k = cam(i).calibration_real, m = kit.mount, seen = kitLensSeen(i);
    $('calib-say').textContent = 'Choose your calibration method';
    $('calib-kit-h').textContent = kit.maker + '\'s OpenYAM kit default calibration';
    $('calib-kit-d-up').textContent = m.up + ' cm'; $('calib-kit-d-fwd').textContent = Math.abs(m.fwd) + ' cm'; $('calib-kit-d-tilt').textContent = m.tilt + '°';
    var lens = $('calib-kit-lens'); lens.innerHTML = '';
    kit.lenses.forEach(function (l) { var o = el('option', '', l.name + ': ' + l.say); o.value = l.id; lens.appendChild(o); });
    lens.value = seen || (k && k.kit && k.kit.lens) || kit.lenses[0].id;
    $('calib-kit-lens-row').hidden = !!seen;   // asked only when the picture cannot tell
    $('calib-kit-use').disabled = false;
    $('calib-choice').hidden = false; $('calib-target').hidden = true; $('calib-log').hidden = true;
    $('calib-go').hidden = true;
  }
  $('calib-board-go').addEventListener('click', function () { board(+$('calib').dataset.camera); });
  // Use the kit's calibration: asked once more (kitask), then saved, then the step closes by itself
  $('calib-kit-use').addEventListener('click', function () {
    $('kitask-say').textContent = 'The camera is placed with Anvil\'s numbers. It applies the next time the project starts: Home, then Restart.';
    $('kitask-say').classList.remove('bad'); $('kitask-yes').disabled = false; $('kitask').hidden = false; $('kitask-yes').focus();
  });
  $('kitask-no').addEventListener('click', function () { $('kitask').hidden = true; });
  $('kitask-yes').addEventListener('click', function () {
    var i = +$('calib').dataset.camera, k = cam(i).calibration_real;
    // the table's height is not the kit's: what this bench measured before (a chessboard round measures it), else the
    // arm standing on the table
    var tableZ = k && typeof k.table_z === 'number' && Math.abs(k.table_z) <= 0.06 ? k.table_z : 0;
    $('kitask-yes').disabled = true;
    tulip.api.get('projects/' + C.proj.id + '/kit-calibration?camera=' + i + '&lens=' + encodeURIComponent($('calib-kit-lens').value) + '&table_z=' + tableZ).then(function (made) {
      cam(i).calibration_real = made;
      return C.saveProject({ cameras: allCams() }).then(function () {
        badge();
        $('kitask').hidden = true; $('calib').hidden = true; lensStop();
        C.notify('Kit calibration saved', 'It applies the next time the project starts: Home, then Restart.');
      });
    }).catch(function (e) {
      $('kitask-say').textContent = 'The kit\'s calibration was not saved: ' + e.message; $('kitask-say').classList.add('bad'); $('kitask-yes').disabled = false;
    });
  });
  function open(i) {
    if (!C.proj || C.blocked() || C.agentBusy) return; var c = cam(i), grip = c.mount.parent === 'gripper';
    if (!tulip.mods().calibration) { C.notify('Calibration', 'This project runs without the calibration module.'); return; }
    if (real() && !grip) { C.notify('Calibration', 'On the real arm only a camera on the gripper is calibrated by this app yet.'); return; }
    run++; state = { camera: i, samples: 0, result: null, running: false };
    $('calib-h').textContent = 'Calibrate the ' + ($('camt' + i).dataset.full || $('camt' + i).textContent).toLowerCase();
    $('calib').classList.toggle('side', real());   // on the real arm the dialog leaves the page (E-STOP, the camera's picture, the arm) in view
    $('calib-log').innerHTML = ''; $('calib-result').hidden = true; $('calib-use').hidden = true; $('calib-saved').hidden = true;
    $('calib-stop').hidden = true; $('calib-solve').hidden = true; $('calib-rough').hidden = true; $('calib-rough-say').hidden = true;
    lensStop();
    $('calib').hidden = false; $('calib').dataset.camera = i;
    // the kit's own camera on the real arm: its maker's numbers first, the chessboard second (kitChoice)
    if (kitFor(i)) { kitChoice(i); return; }
    board(i);
  }
  /* The chessboard round on the real arm, the tag in simulation: nothing starts before the person presses Start or
     First look. */
  function board(i) {
    var grip = cam(i).mount.parent === 'gripper';
    $('calib-choice').hidden = true; $('calib-log').hidden = false;
    $('calib-say').textContent = real()
      ? (tulip.cameraOnly ? 'Camera only: the camera is not on a moving arm, so this is a rehearsal of the steps; its result cannot pass. ' : '') + 'Lay the printed chessboard flat on the table in front of the arm and leave it there. Move the arm (jog or Planner) until the whole board is in the camera\'s picture, then press First look: nothing moves until the board is found. Then each press of Next view moves the arm to one view through DimOS\'s planner, at its normal speed. Keep E-STOP in reach; Stop halts a move at any time.'
      : grip ? 'The tag on the bench stays where it is. The arm looks at it from up to ten sides; from them DimOS solves where the camera sits on the gripper. Keep the bench clear: the arm moves.' : 'The camera looks at the tag on the bench, whose place is known, and its pose in the room is solved from that.';
    $('calib-target').hidden = !real(); if (real()) shownTarget();
    $('calib-go').hidden = false; $('calib-go').disabled = false; $('calib-go').textContent = 'Start';
    if (real()) realButtons();
    // what the calibration will do, until it starts (calibdemo.js): nothing has started in a step just opened. A
    // camera whose lens is to be measured first shows it too, above the lens step, until its first shot or the arm's
    // first move (lensShow, lensArm): before, the lens step came first and the demo only after it, and in the
    // automatic way step 2 started by itself, so on the OpenYAM's USB camera the demo was never seen.
    if (tulip.calibDemo) tulip.calibDemo.show(i);
    if (!real()) return;
    var opened = run;
    rpc('calibration', 'lens_status', [i]).then(function (st) {
      if (opened !== run || $('calib').hidden) return;
      if (st && st.needed && !st.measured) { lensStart(i, st); return; }
      if (st && st.measured) line('The lens was measured in this run' + (st.measured.fx ? ' (focal length ' + Math.round(st.measured.fx) + ' px)' : '') + ': the views use it.');
    }).catch(function () {});
  }
  $('calib-go').addEventListener('click', function () { start(+$('calib').dataset.camera); });
  $('calib-solve').addEventListener('click', function () { solveReal(+$('calib').dataset.camera); });
  $('calib-stop').addEventListener('click', stopMove);
  $('calib-t-type').addEventListener('change', function () { $('calib-t-board').hidden = $('calib-t-type').value !== 'chessboard'; });
  $('calib-no').addEventListener('click', function () { var moving = state && (state.running || state.moving); run++; if (moving) rpc('planner', 'door_cancel').catch(function () {}); $('calib').hidden = true; lensStop(); if (tulip.calibDemo) tulip.calibDemo.hide(); });
  $('calib-rough').addEventListener('click', function () {
    var i = +$('calib').dataset.camera, r = state.result; if (!real() || !r || !r.ok || r.pass !== false || tulip.cameraOnly) return;
    var made = { ok: true, pass: false, rough: true, why: r.why || '', parent: r.parent, translation_xyz: r.translation_xyz, rotation_xyzw: r.rotation_xyzw, error_mm: r.error_mm, reprojection_px: r.reprojection_px == null ? null : r.reprojection_px, samples: r.samples, mount: r.mount || null, table_z: r.table_z == null ? null : r.table_z, date: Date.now() / 1000, target: state.target, lens: r.lens || null };
    cam(i).calibration_real = made;
    var cams = (C.proj.whole || C.proj).cameras.map(function (c) { return { type: c.type, mount: c.mount, calibration: c.calibration || null, calibration_real: c.calibration_real || null }; });
    C.saveProject({ cameras: cams }).then(function () {
      $('calib-rough').hidden = true; $('calib-saved').hidden = false; badge();
      line('Saved with the project, marked rough.');
    });
  });
  $('calib-use').addEventListener('click', function () {
    var i = +$('calib').dataset.camera, r = state.result; if (!r || !r.ok || (real() && r.pass === false)) return;
    var made = { ok: true, pass: r.pass !== false, why: r.why || '', parent: r.parent, translation_xyz: r.translation_xyz, rotation_xyzw: r.rotation_xyzw, error_mm: r.error_mm, reprojection_px: r.reprojection_px == null ? null : r.reprojection_px, samples: r.samples, mount: r.mount || null, table_z: r.table_z == null ? null : r.table_z, date: Date.now() / 1000, lens: r.lens || null };
    // the project's whole camera list: on real hardware the page runs with the wrist camera alone (proj.whole has them all)
    var cams = function () { return (C.proj.whole || C.proj).cameras.map(function (c) { return { type: c.type, mount: c.mount, calibration: c.calibration || null, calibration_real: c.calibration_real || null }; }); };
    if (real()) {
      // never a relaunch on the real arm by itself: the person puts the arm at rest and opens the project again
      cam(i).calibration_real = Object.assign(made, { target: state.target });
      C.saveProject({ cameras: cams() }).then(function () {
        $('calib-use').hidden = true; $('calib-saved').hidden = false; badge();
        line('Saved with the project.');
      });
      return;
    }
    delete made.pass; delete made.why;   // in simulation a calibration is used as before, whatever the verdict says
    cam(i).calibration = made;
    $('calib').hidden = true;
    C.saveProject({ cameras: cams() }).then(function () { tulip.relaunch(); });   // skills use the calibrated pose from the next start
  });
  document.querySelectorAll('.calb').forEach(function (b) { b.addEventListener('click', function () { open(+b.dataset.cam); }); });
  $('calib-need-go').addEventListener('click', function () { for (var i = 0; i < C.proj.cameras.length; i++) if (!calibrated(i)) { open(i); return; } });
  tulip.onProject = (tulip.onProject || []).concat([function () { $('calib').hidden = true; badge(); }]);
  // on the real arm the buttons follow E-STOP and the arm's holder while the dialog is open
  setInterval(function () { if (real() && !$('calib').hidden && state) realButtons(); }, 500);
  tulip.calibrate = { open: open, badge: badge, views: views, boardTest: boardTest, target: target, get state() { return state; } };
})();
