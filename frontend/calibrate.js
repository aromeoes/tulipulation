/* Tulipulation: camera calibration against the arm. The same guided step in simulation and on hardware: a tag on the
   bench (the scene's tag in simulation), the arm visits several poses that see it (a camera on the gripper) or the
   camera looks at it once (a fixed camera), and the app shows the camera's pose and its error. The solver is the
   blueprint's HandEyeCalibration module; the moves go through DimOS's planner. Until a project's cameras are
   calibrated its blueprint has no pick skills, and the agent panel says so. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, rpc = tulip.rpc;
  var run = 0, state = null;
  // joint offsets from the home pose (first joint, then the last three): views of the tag from different sides
  var OFFSETS = [[0, 0, 0, 0], [0.12, 0, 0.10, 0], [-0.12, 0, -0.10, 0.15], [0.06, 0.12, 0, -0.2], [-0.06, -0.12, 0.10, 0.2], [0.10, 0.08, -0.12, 0.25], [-0.10, 0.10, 0.12, -0.25], [0, -0.10, -0.10, 0.10], [0.15, -0.05, 0.05, -0.1], [-0.15, 0.05, -0.05, 0.1]];
  function cam(i) { return C.proj.cameras[i]; }
  function calibrated(i) { var c = cam(i); return !!(c && c.calibration && c.calibration.ok); }
  tulip.calibrated = function () { return !!C.proj && C.proj.cameras.every(function (c, i) { return calibrated(i); }); };
  function badge() {
    if (!C.proj) return;
    for (var i = 0; i < 4; i++) {
      var b = $('calb' + i); if (!b) continue; var c = cam(i); b.hidden = !c; if (!c) continue;
      b.textContent = calibrated(i) ? 'Calibrated' : 'Calibrate'; b.classList.toggle('pri', !calibrated(i));
      b.title = calibrated(i) ? 'Calibrated ' + new Date(c.calibration.date * 1000).toLocaleString() + ', error ' + c.calibration.error_mm + ' mm. Press to calibrate again' : 'This camera is not calibrated against the arm yet: picking is off until it is';
    }
    var need = !tulip.calibrated(); $('calib-need').hidden = !need || !tulip.mods().agent;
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
      $('calib-err').textContent = result.error_mm.toFixed(1) + ' mm over ' + result.samples + ' views';
      $('calib-use').hidden = false;
    };
    if (!grip) { line('Looking at the tag…'); rpc('calibration', 'calibration_fixed', [i]).then(done).catch(function (e) { done({ ok: false, message: e.message }); }); return; }
    rpc('calibration', 'calibration_reset', [i]).then(function () { return rpc('planner', 'door_status'); }).then(function (s) {
      var home = s.presets.home.position, n = home.length, k = 0;
      function next() {
        if (mine !== run) return;
        if (k >= OFFSETS.length || state.samples >= 8) return rpc('calibration', 'calibration_solve', [i]).then(done);
        var o = OFFSETS[k++], q = home.slice(); q[0] += o[0]; q[n - 3] += o[1]; q[n - 2] += o[2]; q[n - 1] += o[3];
        var row = line('Pose ' + k + ': moving…');
        return moveTo(q).then(function (ok) {
          if (!ok) { row.textContent = 'Pose ' + k + ': the arm could not go there, skipped'; return next(); }
          return C.wait(900).then(function () { return rpc('calibration', 'calibration_capture', [i]); }).then(function (r) {
            if (r.ok) { state.samples = r.samples; row.textContent = 'Pose ' + k + ': tag seen at ' + (r.distance_m * 100).toFixed(0) + ' cm (' + r.samples + ' views)'; } else row.textContent = 'Pose ' + k + ': ' + r.message + ', skipped';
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
    $('calib-h').textContent = 'Calibrate the ' + $('camt' + i).textContent.toLowerCase();
    $('calib-say').textContent = grip ? 'The tag on the bench stays where it is. The arm visits up to ten poses that look at it; from them DimOS solves where the camera sits on the gripper. Keep the bench clear: the arm moves.' : 'The camera looks at the tag on the bench, whose place is known, and its pose in the room is solved from that.';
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
