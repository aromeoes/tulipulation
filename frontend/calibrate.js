/* Tulipulation: camera calibration against the arm. The same guided step in simulation and on hardware: a tag on the
   bench (the scene's tag in simulation), the arm visits several poses that see it (a camera on the gripper) or the
   camera looks at it once (a fixed camera), and the app shows the camera's pose and its error. The solver is the
   blueprint's HandEyeCalibration module; the moves go through DimOS's planner. Until a project's cameras are
   calibrated its blueprint has no pick skills, and the agent panel says so. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, rpc = tulip.rpc;
  var run = 0, state = null;
  var T = C.T;
  /* Views of the tag for a camera on the gripper. Joint poses around the home pose are tried on the arm's model in the
     page: one is kept if, with the camera where the project believes it is (its mount, or an earlier calibration), the
     tag would be well inside the picture. From those, the ones whose viewing directions differ most are visited: the
     solver needs views that are tilted and rolled against each other, not only shifted. */
  function views(tag, handFromCamera, home, names) {
    var G = tulip.planner.ghost(), W = tulip.world(), found = [], rnd = 12345;
    function random() { rnd = (rnd * 1103515245 + 12345) & 0x7fffffff; return rnd / 0x7fffffff; }
    var keep = G.q ? G.q.slice() : null, keepNames = G.names, tagV = new T.Vector3().fromArray(tag), m = new T.Matrix4(), inv = new T.Matrix4(), p = new T.Vector3();
    var lim = names.map(function (n) { var J = G.ghost.joints[n] || G.ghost.joints[n.split('/').pop()]; return J ? [J.j.lower, J.j.upper] : [-3, 3]; });
    var far = [];
    for (var k = 0; k < 8000; k++) {
      var q = home.map(function (v, j) { var span = j === 0 ? 0.9 : j >= home.length - 3 ? 0.7 : 0.8; return Math.min(lim[j][1] - 0.05, Math.max(lim[j][0] + 0.05, v + (random() * 2 - 1) * span)); });
      names.forEach(function (n, j) { G.ghost.setQ(G.ghost.joints[n] ? n : n.split('/').pop(), q[j]); });
      G.ghost.root.updateMatrixWorld(true);
      m.copy(W.world.matrixWorld).invert().multiply(G.gtcp.matrixWorld).multiply(handFromCamera);   // world <- camera optical
      p.copy(tagV).applyMatrix4(inv.copy(m).invert());                                           // the tag in the camera
      var e = m.elements, down = -e[10];                                                          // how much the camera looks down
      if (p.z < 0.25 || p.z > 0.6 || Math.abs(p.x / p.z) > 0.42 || Math.abs(p.y / p.z) > 0.30 || down < 0.45) continue;
      if (new T.Vector3().setFromMatrixPosition(m).z < 0.18) continue;                            // keep the camera off the table
      (p.z < 0.42 ? found : far).push({ q: q, z: new T.Vector3(e[8], e[9], e[10]), x: new T.Vector3(e[0], e[1], e[2]) });   // near views first: the tag is small
    }
    if (found.length < 30) found = found.concat(far);
    if (keep) keepNames.forEach(function (n, j) { G.ghost.setQ(G.ghost.joints[n] ? n : n.split('/').pop(), keep[j]); });
    // greedy: each next view is the one furthest (in viewing direction and roll) from those already chosen
    var chosen = [];
    while (chosen.length < 18 && found.length) {
      var best = -1, bestD = -1;
      found.forEach(function (f, idx) {
        var dmin = chosen.length ? Math.min.apply(null, chosen.map(function (c) { return Math.acos(Math.min(1, f.z.dot(c.z))) + Math.acos(Math.min(1, Math.abs(f.x.dot(c.x)))) * 0.7; })) : 1 - Math.abs(f.q[0] - home[0]);
        if (dmin > bestD) { bestD = dmin; best = idx; }
      });
      chosen.push(found.splice(best, 1)[0]);
    }
    return chosen;
  }
  function cam(i) { return C.proj.cameras[i]; }
  // a calibration made on the simulated bench says nothing about the real camera: on real hardware none counts yet
  function calibrated(i) { var c = cam(i); return !tulip.real && !!(c && c.calibration && c.calibration.ok); }
  tulip.calibrated = function () { return !!C.proj && C.proj.cameras.every(function (c, i) { return calibrated(i); }); };
  function badge() {
    if (!C.proj) return;
    for (var i = 0; i < 4; i++) {
      var b = $('calb' + i); if (!b) continue; var c = cam(i); b.hidden = !c; if (!c) continue;
      if (tulip.real) { b.textContent = 'Not calibrated'; b.classList.remove('pri'); b.disabled = true; b.title = 'A real camera is never placed by its mount. Calibrating it against the real arm comes in a later step: until then the agent names what is in the picture, without positions'; continue; }
      b.disabled = false;
      var mount = !calibrated(i) && !!C.proj.trust_mount; b.textContent = calibrated(i) ? 'Calibrated' : mount ? 'Pose from mount (simulation)' : 'Not calibrated'; b.classList.toggle('pri', !calibrated(i) && !mount); if (mount) b.dataset.mount = '1'; else delete b.dataset.mount;
      b.title = calibrated(i) ? 'Calibrated ' + new Date(c.calibration.date * 1000).toLocaleString() + ', error ' + c.calibration.error_mm + ' mm. Press to calibrate again' : (mount ? 'In simulation the camera is where its mount says: the agent sees with that pose. Press to calibrate against the arm instead; the result then replaces it' : 'This camera is not calibrated against the arm yet. Until it is, the agent can say what is in the picture but not where it is, and cannot pick or place. Press to calibrate');
    }
    // the agent's sight: the scan, pick and place skills are in the run only with a camera, and only once it is calibrated
    // a real camera's place is never taken from its mount
    var none = !C.proj.cameras.length, need = none || (!tulip.calibrated() && (!C.proj.trust_mount || !!tulip.real)), first = -1;
    for (var k = 0; k < C.proj.cameras.length; k++) if (!calibrated(k) && first < 0) first = k;
    $('calib-need').hidden = !need || !tulip.mods().agent;
    var which = String($('camt' + Math.max(0, first)).dataset.full || $('camt' + Math.max(0, first)).textContent).toLowerCase(), picture = !!tulip.mods().scene && !tulip.mods().pick;
    $('calib-need-txt').textContent = none ? 'The agent cannot see: this project has no camera. Seeing needs one.' : picture && tulip.cameraOnly ? 'The agent sees what is in the picture. No arm is connected in this mode, so nothing can be picked or placed.' : picture ? 'The agent sees what is in the picture, but not where: calibrate the ' + which + ' to pick and place.' : 'The agent cannot see yet: calibrate the ' + which + ' first.';
    $('calib-need-go').hidden = none || !!tulip.real;   // calibrating against the real arm is not built yet
    tulip.sight = { sees: !!tulip.mods().pick, cameras: C.proj.cameras.length, calibrated: !need, why: none ? 'This project has no camera' : need ? 'Calibrate the camera first' : '' };
    if (tulip.agentChips) tulip.agentChips();
  }
  function line(text, cls) { var d = el('div', cls || '', text); $('calib-log').appendChild(d); $('calib-log').scrollTop = 1e6; return d; }
  function waitJoints(target, seconds) {
    var t0 = performance.now();
    return (function poll() {
      return rpc('planner', 'door_status').then(function (s) {
        var off = Math.max.apply(null, s.joints.position.map(function (v, k) { return Math.abs(v - target[k]); }));
        if (off < 0.02 && s.state !== 'EXECUTING') return true;
        if (performance.now() - t0 > seconds * 1000) return false;
        return C.wait(300).then(poll);
      });
    })();
  }
  function moveTo(q) {
    return rpc('planner', 'door_plan_joints', [q]).then(function (p) { if (!p.ok) return false; return rpc('planner', 'door_execute').then(function (r) { return r.ok ? waitJoints(q, 40) : false; }); });
  }
  function start(i) {
    var mine = ++run, c = cam(i), grip = c.mount.parent === 'gripper';
    state = { camera: i, samples: 0, result: null, running: true }; tulip.calibration = state;
    $('calib-go').disabled = true; $('calib-use').hidden = true; $('calib-log').innerHTML = ''; $('calib-result').hidden = true;
    var done = function (result) {
      if (mine !== run) return; state.running = false; state.result = result; $('calib-go').disabled = false; $('calib-go').textContent = 'Run again';
      if (!result || !result.ok) { line('Calibration failed: ' + ((result && result.message) || 'not enough views of the tag'), 'bad'); return; }
      $('calib-result').hidden = false; var m = result.mount;
      $('calib-pose').textContent = m ? (grip ? 'On the gripper: ' : 'On the table: ') + m.fwd + ' cm ahead, ' + m.left + ' cm left, ' + m.up + ' cm above · tilt ' + m.tilt + '°, pan ' + m.pan + '°, roll ' + m.roll + '°' : 'x ' + result.translation_xyz.map(function (v) { return (v * 100).toFixed(1); }).join(' cm, ') + ' cm from the ' + (grip ? 'fingertips' : 'arm\'s base');
      $('calib-err').textContent = result.error_mm.toFixed(1) + ' mm over ' + result.samples + ' views' + (result.dropped ? ' (' + result.dropped + ' left out)' : '');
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
  function open(i) {
    if (!C.proj || C.blocked() || C.agentBusy) return; var c = cam(i), grip = c.mount.parent === 'gripper';
    if (!tulip.mods().calibration) { C.notify('Calibration', 'This project runs without the calibration module.'); return; }
    state = { camera: i, samples: 0, result: null, running: false };
    $('calib-h').textContent = 'Calibrate the ' + ($('camt' + i).dataset.full || $('camt' + i).textContent).toLowerCase();
    $('calib-say').textContent = grip ? 'The tag on the bench stays where it is. The arm looks at it from up to ten sides; from them DimOS solves where the camera sits on the gripper. Keep the bench clear: the arm moves.' : 'The camera looks at the tag on the bench, whose place is known, and its pose in the room is solved from that.';
    $('calib-log').innerHTML = ''; $('calib-result').hidden = true; $('calib-use').hidden = true; $('calib-go').disabled = false; $('calib-go').textContent = 'Start'; $('calib').hidden = false; $('calib').dataset.camera = i;
  }
  $('calib-go').addEventListener('click', function () { start(+$('calib').dataset.camera); });
  $('calib-no').addEventListener('click', function () { run++; if (state && state.running) rpc('planner', 'door_cancel').catch(function () {}); $('calib').hidden = true; });
  $('calib-use').addEventListener('click', function () {
    var i = +$('calib').dataset.camera, r = state.result; if (!r || !r.ok) return;
    cam(i).calibration = { ok: true, parent: r.parent, translation_xyz: r.translation_xyz, rotation_xyzw: r.rotation_xyzw, error_mm: r.error_mm, samples: r.samples, mount: r.mount || null, date: Date.now() / 1000 };
    $('calib').hidden = true;
    C.saveProject({ cameras: C.proj.cameras.map(function (c) { return { type: c.type, mount: c.mount, calibration: c.calibration || null }; }) }).then(function () { tulip.relaunch(); });   // skills use the calibrated pose from the next start
  });
  document.querySelectorAll('.calb').forEach(function (b) { b.addEventListener('click', function () { open(+b.dataset.cam); }); });
  $('calib-need-go').addEventListener('click', function () { for (var i = 0; i < C.proj.cameras.length; i++) if (!calibrated(i)) { open(i); return; } });
  tulip.onProject = (tulip.onProject || []).concat([function () { $('calib').hidden = true; badge(); }]);
  tulip.calibrate = { open: open, badge: badge };
})();
