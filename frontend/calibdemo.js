/* What the calibration will do, shown before it starts: this project's own arm (its model, as the planner draws it)
   moves its wrist camera over a printed chessboard on the table, takes ten pictures of it, the lens and the camera's
   place on the hand are solved, and the round starts again. It only draws: nothing is sent to the arm.

   The views are found on the arm itself, as the calibration step finds its own (calibrate.js, views()): joint poses
   are tried on the model, and kept when the camera looks down at the board from 22 to 60 cm with the board near the
   middle of its picture and no link near the table; from those the ten that differ most are visited, each move kept
   above the table. The camera is drawn as its viewing cone, where DimOS says it sits on the hand (camera_poses), never
   as a drawn camera. Shown in the calibration step until First look (or Start) is pressed (calibrate.js). */
(function () {
  var tulip = window.tulip; if (!tulip || !tulip.ctx || !tulip.ctx.T) return;
  var C = tulip.ctx, T = C.T, $ = C.$;
  var SHOTS = 10, FIRST_S = 1.6, MOVE_S = 1.0, HOLD_S = 0.55, SOLVE_S = 2.4, BACK_S = 1.4, REST_S = 0.6;
  var SQUARES = [10, 7], SQUARE_M = 0.024;   // the printed board: 10 x 7 squares, 9 x 6 inner corners
  var demo = null, raf = 0, last = 0, playing = false, wanted = false, reduced = false, camera = 0;

  function cssv(el, name, fallback) { var v = getComputedStyle(el).getPropertyValue(name).trim(); return v || fallback; }
  function cameraFrame(i) { return (i === 0 ? 'wrist_camera' : 'cam' + i) + '_color_optical_frame'; }
  function smooth(f) { f = Math.max(0, Math.min(1, f)); return f * f * (3 - 2 * f); }

  /* ───────── the arm and where its camera sits ───────── */
  function limitsOf(J) { return J.j.type === 'continuous' ? [-Math.PI, Math.PI] : [J.j.lower, J.j.upper]; }
  function setPose(d, q) { d.arm.chain.forEach(function (J, i) { d.arm.setQ(J.j.name, q[i]); }); d.arm.root.updateMatrixWorld(true); }
  // in the arm's own frame (z up, the table at z 0): the stage turns it to three.js's y up (d.worldInv undoes that)
  function cameraWorld(d, out) { return out.copy(d.worldInv).multiply(d.tcp.matrixWorld).multiply(d.handFromCamera); }
  function heights(d) { var out = {}, p = new T.Vector3(); for (var n in d.arm.links) { p.setFromMatrixPosition(d.arm.links[n].matrixWorld).applyMatrix4(d.worldInv); out[n] = p.z; } return out; }
  function clear(d, low) { var h = heights(d); for (var n in h) if (!low[n] && h[n] < 0.04) return false; return true; }
  /* hand <- camera optical frame: DimOS's, when the run has the camera's poses; else a stand-in a few cm behind the tip,
     looking along it (only until the run says where the camera is: the demo draws a cone, not a camera) */
  function handFromCamera(i) {
    var fallback = new T.Matrix4().makeTranslation(0, 0, -0.05);
    if (!tulip.rpc) return Promise.resolve(fallback);
    return tulip.rpc('cameraposes', 'camera_poses').then(function (poses) {
      poses = (poses || []).filter(function (p) { return p.parent !== 'world'; });
      var p = poses.filter(function (x) { return x.frame === cameraFrame(i); })[0] || poses[0];
      if (!p) return fallback;
      return new T.Matrix4().compose(new T.Vector3().fromArray(p.translation_xyz), new T.Quaternion().fromArray(p.rotation_xyzw), new T.Vector3(1, 1, 1));
    }).catch(function () { return fallback; });
  }

  /* ───────── the views: found on the model, as the calibration step finds its own ───────── */
  function plan(d) {
    var rnd = 20261126; function random() { rnd = (rnd * 1103515245 + 12345) & 0x7fffffff; return rnd / 0x7fffffff; }
    var lims = d.arm.chain.map(limitsOf);
    var rest = lims.map(function (l) { return Math.max(l[0], Math.min(l[1], 0)); });
    setPose(d, rest); var h0 = heights(d), low = {}; for (var n0 in h0) if (h0[n0] < 0.08) low[n0] = true;
    var m = new T.Matrix4(), inv = new T.Matrix4(), c = new T.Vector3(), z = new T.Vector3(), x = new T.Vector3(), p = new T.Vector3();
    function look(q) { setPose(d, q); cameraWorld(d, m); c.setFromMatrixPosition(m); z.setFromMatrixColumn(m, 2); x.setFromMatrixColumn(m, 0); return -z.z; }
    // a first look straight down at the table in front of the arm: where the board lies is where it looks
    var seed = null, best = 1e9;
    function hit() { return [c.x - z.x * c.z / z.z, c.y - z.y * c.z / z.z]; }   // where the camera looks on the table
    for (var k = 0; k < 4000; k++) {
      var q = lims.map(function (l) { return l[0] + 0.05 + random() * Math.max(0, l[1] - l[0] - 0.1); });
      var down = look(q); if (down < 0.8 || c.z < 0.28 || c.z > 0.48) continue;
      // turn the base so that the spot it looks at is straight in front of the arm (the base turns it about z; its
      // axis may point either way, so both turns are tried)
      var h = hit(), yaw = Math.atan2(h[1], h[0]), turned = null;
      [-yaw, yaw].some(function (dy) {
        var qq = q.slice(); qq[0] += dy; if (qq[0] < lims[0][0] + 0.03 || qq[0] > lims[0][1] - 0.03) return false;
        look(qq); var hh = hit(); if (Math.abs(hh[1]) < 0.03) { turned = qq; return true; } return false;
      });
      if (!turned) continue;
      down = look(turned); h = hit();
      if (h[0] < 0.22 || h[0] > 0.42 || !clear(d, low)) continue;
      var score = Math.abs(h[1]) * 4 + Math.abs(c.z - 0.38) + Math.abs(h[0] - 0.32) + (1 - down);
      if (score < best) { best = score; seed = turned; }
    }
    if (!seed) return null;
    look(seed); var t = -c.z / z.z, board = new T.Vector3(c.x + z.x * t, c.y + z.y * t, 0);
    // views around it that see the board near the middle of the picture, looking down, clear of the table
    var found = [];
    for (k = 0; k < 3000; k++) {
      q = seed.map(function (v, j) { return Math.max(lims[j][0] + 0.03, Math.min(lims[j][1] - 0.03, v + (random() * 2 - 1) * 0.55)); });
      down = look(q); p.copy(board).applyMatrix4(inv.copy(m).invert());
      if (down < 0.5 || c.z < 0.2 || p.z < 0.22 || p.z > 0.6 || Math.abs(p.x / p.z) > 0.2 || Math.abs(p.y / p.z) > 0.15 || !clear(d, low)) continue;
      found.push({ q: q, z: z.clone(), x: x.clone(), d: p.z });
    }
    // the ten that differ most in viewing direction, roll and distance (as calibrate.js views())
    var chosen = [];
    while (chosen.length < SHOTS && found.length) {
      var bi = -1, bd = -1;
      found.forEach(function (f, idx) {
        var dmin = chosen.length ? Math.min.apply(null, chosen.map(function (o) { return Math.acos(Math.min(1, f.z.dot(o.z))) + Math.acos(Math.min(1, Math.abs(f.x.dot(o.x)))) * 0.7 + Math.abs(f.d - o.d) * 3; })) : 1e9;
        if (dmin > bd) { bd = dmin; bi = idx; }
      });
      chosen.push(found.splice(bi, 1)[0]);
    }
    if (!chosen.length) return null;
    // visited in the order that keeps each move short, every move kept above the table
    function leg(a, b) { for (var s = 1; s < 8; s++) { var f = s / 8; setPose(d, a.map(function (v, j) { return v + (b[j] - v) * f; })); if (!clear(d, low)) return false; } return true; }
    var order = [], at = seed;
    while (chosen.length) {
      var ni = -1, nd = 1e9;
      chosen.forEach(function (o, idx) { var dd = Math.max.apply(null, o.q.map(function (v, j) { return Math.abs(v - at[j]); })); if (dd < nd && leg(at, o.q)) { nd = dd; ni = idx; } });
      if (ni < 0) break;
      at = chosen[ni].q; order.push(at); chosen.splice(ni, 1);
    }
    if (!order.length) return null;
    var distinct = order.length;
    while (order.length < SHOTS) order.push(order[order.length % distinct]);   // fewer than ten found: the same views again
    var start = leg(rest, order[0]) ? [rest] : [rest, seed];
    if (start.length > 1 && !leg(seed, order[0])) start = [rest];
    return { rest: rest, seed: seed, board: board, views: order, via: start.slice(1), home: leg(order[order.length - 1], rest) ? [] : [seed] };
  }
  /* the round as a timeline: { at, q, phase, shot, flash } for a time in seconds (the loop's own clock) */
  function timeline(pl) {
    var segs = [], qs = [pl.rest].concat(pl.via);
    function move(a, b, dur) { segs.push({ kind: 'move', a: a, b: b, dur: dur }); }
    for (var i = 1; i < qs.length; i++) move(qs[i - 1], qs[i], FIRST_S * 0.6);
    move(qs[qs.length - 1], pl.views[0], FIRST_S);
    pl.views.forEach(function (q, k) {
      if (k) move(pl.views[k - 1], q, MOVE_S);
      segs.push({ kind: 'shot', a: q, b: q, dur: HOLD_S, shot: k + 1 });
    });
    var end = pl.views[pl.views.length - 1];
    segs.push({ kind: 'solve', a: end, b: end, dur: SOLVE_S, shot: SHOTS });
    var back = [end].concat(pl.home, [pl.rest]);
    for (i = 1; i < back.length; i++) move(back[i - 1], back[i], BACK_S / (back.length - 1));
    segs.push({ kind: 'rest', a: pl.rest, b: pl.rest, dur: REST_S, shot: 0 });
    var total = segs.reduce(function (s, g) { return s + g.dur; }, 0);
    return {
      total: total,
      at: function (time) {
        var t = ((time % total) + total) % total;
        for (var j = 0; j < segs.length; j++) {
          var g = segs[j];
          if (t < g.dur || j === segs.length - 1) {
            var f = Math.min(1, t / g.dur), w = g.kind === 'move' ? smooth(f) : 0;
            var shots = 0; for (var s = 0; s < j; s++) if (segs[s].kind === 'shot') shots = segs[s].shot;
            if (g.kind === 'shot') shots = g.shot;
            if (g.kind === 'solve') shots = SHOTS;
            if (g.kind === 'rest') shots = 0;
            return { q: g.a.map(function (v, k) { return v + (g.b[k] - v) * w; }), phase: g.kind, shots: shots, flash: g.kind === 'shot' ? Math.exp(-t / 0.18) : 0, solved: g.kind === 'solve' ? smooth(t / 0.5) : 0 };
          }
          t -= g.dur;
        }
        return null;
      },
    };
  }

  /* ───────── the stage ───────── */
  function boardMesh() {
    var px = 40, c = document.createElement('canvas'); c.width = (SQUARES[0] + 1) * px; c.height = (SQUARES[1] + 1) * px;
    var g = c.getContext('2d'); g.fillStyle = '#ffffff'; g.fillRect(0, 0, c.width, c.height); g.fillStyle = '#111111';
    for (var i = 0; i < SQUARES[0]; i++) for (var j = 0; j < SQUARES[1]; j++) if ((i + j) % 2 === 0) g.fillRect(px / 2 + i * px, px / 2 + j * px, px, px);
    var tex = new T.CanvasTexture(c); tex.encoding = T.sRGBEncoding; tex.anisotropy = 4;
    var w = (SQUARES[0] + 1) * SQUARE_M, h = (SQUARES[1] + 1) * SQUARE_M;
    var mesh = new T.Mesh(new T.PlaneGeometry(w, h), new T.MeshStandardMaterial({ map: tex, roughness: 0.85 })); mesh.receiveShadow = true;
    return mesh;
  }
  function cornerDots(color) {
    var pts = [];
    for (var i = 1; i < SQUARES[0]; i++) for (var j = 1; j < SQUARES[1]; j++) pts.push((i - SQUARES[0] / 2) * SQUARE_M, (j - SQUARES[1] / 2) * SQUARE_M, 0.0015);
    var g = new T.BufferGeometry(); g.setAttribute('position', new T.Float32BufferAttribute(pts, 3));
    return new T.Points(g, new T.PointsMaterial({ color: color, size: 5, sizeAttenuation: false, transparent: true, opacity: 0, depthWrite: false }));
  }
  function cone(color) {
    // the camera's viewing cone in its optical frame (z forward, x right, y down): 60 by 45 degrees, 9 cm deep
    var dz = 0.09, hx = Math.tan(T.MathUtils.degToRad(30)) * dz, hy = Math.tan(T.MathUtils.degToRad(22.5)) * dz;
    var cs = [[-hx, -hy], [hx, -hy], [hx, hy], [-hx, hy]], pts = [];
    cs.forEach(function (q, k) { var n = cs[(k + 1) % 4]; pts.push(0, 0, 0, q[0], q[1], dz, q[0], q[1], dz, n[0], n[1], dz); });
    var g = new T.BufferGeometry(); g.setAttribute('position', new T.Float32BufferAttribute(pts, 3));
    var lines = new T.LineSegments(g, new T.LineBasicMaterial({ color: color, transparent: true, opacity: 0.85 }));
    var face = new T.Mesh(new T.PlaneGeometry(2 * hx, 2 * hy), new T.MeshBasicMaterial({ color: color, transparent: true, opacity: 0, side: T.DoubleSide, depthWrite: false }));
    face.position.z = dz;
    var group = new T.Group(); group.add(lines); group.add(face); group.userData = { lines: lines, face: face };
    return group;
  }
  function room(renderer) {
    // soft reflections for the arm's metal parts, from a plain bright room (no image file)
    var s = new T.Scene(), g = new T.BoxGeometry(1, 1, 1);
    s.add(new T.Mesh(new T.BoxGeometry(10, 6, 10), new T.MeshBasicMaterial({ color: 0xb9b7b2, side: T.BackSide })));
    [[0, 2.9, 0, 6, 0.05, 6, 2.6], [-4.9, 1, 1, 0.05, 2.5, 4, 1.6], [2, 0.5, -4.9, 5, 2, 0.05, 1.2]].forEach(function (q) {
      var mm = new T.Mesh(g, new T.MeshBasicMaterial({ color: new T.Color(1, 0.99, 0.97).multiplyScalar(q[6]) })); mm.position.set(q[0], q[1], q[2]); mm.scale.set(q[3], q[4], q[5]); s.add(mm);
    });
    var pm = new T.PMREMGenerator(renderer), tex = pm.fromScene(s, 0.03).texture; pm.dispose(); return tex;
  }
  function build(box, model, data, armInfo, hc, accent, ok) {
    var canvas = box.querySelector('canvas'), renderer;
    try { renderer = new T.WebGLRenderer({ canvas: canvas, antialias: true, alpha: true }); } catch (e) { return null; }
    renderer.outputEncoding = T.sRGBEncoding; renderer.toneMapping = T.ACESFilmicToneMapping; renderer.toneMappingExposure = 0.95;
    renderer.shadowMap.enabled = true; renderer.shadowMap.type = T.PCFSoftShadowMap; renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setClearColor(0x000000, 0);   // the page's own ground shows through (the figure's background)
    var scene = new T.Scene(); scene.environment = room(renderer);
    var world = new T.Group(); world.rotation.x = -Math.PI / 2; scene.add(world);   // the arm's frames are z-up
    scene.add(new T.HemisphereLight(0xffffff, 0xd9d6cf, 0.55));
    var sun = new T.DirectionalLight(0xffffff, 1.1); sun.position.set(-0.6, 1.4, 0.5); sun.castShadow = true; sun.shadow.mapSize.set(1024, 1024);
    sun.shadow.camera.left = -0.7; sun.shadow.camera.right = 0.7; sun.shadow.camera.top = 0.7; sun.shadow.camera.bottom = -0.7; sun.shadow.radius = 4; scene.add(sun);
    var floor = new T.Mesh(new T.PlaneGeometry(3, 3), new T.ShadowMaterial({ opacity: 0.12 })); floor.receiveShadow = true; world.add(floor);
    var arm = C.buildArm(data); arm.root.position.z = armInfo.mount_z || 0; world.add(arm.root);
    arm.root.traverse(function (o) { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
    var tcp = new T.Group();
    if (armInfo.tcp && arm.links[armInfo.tcp.link]) { tcp.position.fromArray(armInfo.tcp.xyz); tcp.rotation.set(armInfo.tcp.rpy[0], armInfo.tcp.rpy[1], armInfo.tcp.rpy[2], 'ZYX'); arm.links[armInfo.tcp.link].add(tcp); } else arm.root.add(tcp);
    var d = { model: model, renderer: renderer, scene: scene, world: world, arm: arm, tcp: tcp, handFromCamera: hc, box: box };
    scene.updateMatrixWorld(true); d.worldInv = new T.Matrix4().copy(world.matrixWorld).invert();
    var pl = plan(d); d.plan = pl; d.timeline = pl ? timeline(pl) : null;
    var board = boardMesh(), dots = cornerDots(accent); board.add(dots); world.add(board);
    var at = pl ? pl.board : new T.Vector3(0.3, 0, 0); board.position.set(at.x, at.y, 0.001);
    var rig = cone(accent); tcp.add(rig); rig.matrixAutoUpdate = false; rig.matrix.copy(hc); rig.visible = !!pl;
    d.board = board; d.dots = dots; d.rig = rig; d.accent = accent; d.ok = ok;
    // the view: from the front and to the side, above; the arm at rest and at its first look, and the board, in frame
    var cam = new T.PerspectiveCamera(30, 2, 0.02, 20), box3 = new T.Box3(), v = new T.Vector3();
    function take(q) { if (q) setPose(d, q); for (var n in arm.links) box3.expandByPoint(v.setFromMatrixPosition(arm.links[n].matrixWorld)); }
    take(pl ? pl.rest : null); if (pl) take(pl.seed);
    [[-1, -1], [1, -1], [1, 1], [-1, 1]].forEach(function (s) { box3.expandByPoint(v.set(at.x + s[0] * 0.13, at.y + s[1] * 0.09, 0).applyMatrix4(world.matrixWorld)); });
    var sphere = box3.getBoundingSphere(new T.Sphere()), dist = sphere.radius / Math.sin(T.MathUtils.degToRad(15)) * 0.9;
    cam.position.copy(sphere.center).add(new T.Vector3(0.62, 0.48, 0.62).normalize().multiplyScalar(dist)); cam.lookAt(sphere.center); d.cam = cam;
    if (pl) setPose(d, pl.rest);
    return d;
  }
  function size(d) {
    var w = Math.max(120, d.box.clientWidth), h = Math.round(w / 2);
    if (d.w === w) return; d.w = w; d.renderer.setSize(w, h, false); d.renderer.domElement.style.height = h + 'px'; d.cam.aspect = w / h; d.cam.updateProjectionMatrix();
  }

  /* ───────── one frame, and the loop ───────── */
  function frame(d, time) {
    var say = $('calib-demo-say');
    if (!d.timeline) { say.textContent = 'The arm looks at the board from about ten sides; then the lens and the camera\'s place are solved.'; size(d); d.renderer.render(d.scene, d.cam); return; }
    var s = d.timeline.at(time);
    setPose(d, s.q);
    var lines = d.rig.userData.lines.material, face = d.rig.userData.face.material;
    face.opacity = 0.35 * s.flash; lines.opacity = 0.55 + 0.45 * Math.max(s.flash, s.phase === 'shot' ? 0.3 : 0);
    // the board's inner corners, as the picture finds them: during a shot, and all of them once it is solved
    d.dots.material.opacity = s.phase === 'shot' ? Math.min(1, 0.35 + s.flash * 1.6) : s.phase === 'solve' ? 0.9 : 0;
    d.dots.material.color.set(s.phase === 'solve' ? d.ok : d.accent);
    var count = $('calib-demo-count');
    if (s.phase === 'solve') { count.textContent = 'Calibrated: lens measured, camera placed on the hand'; count.dataset.state = 'done'; }
    else if (s.phase === 'rest' || !s.shots) { count.textContent = 'Shots 0 of ' + SHOTS; count.dataset.state = ''; }
    else { count.textContent = 'Shots ' + s.shots + ' of ' + SHOTS; count.dataset.state = ''; }
    size(d); d.renderer.render(d.scene, d.cam);
  }
  function loop(now) {
    raf = 0; if (!demo || !wanted) return;
    var box = $('calib-demo'), seen = !box.hidden && box.offsetParent !== null && !document.hidden;
    if (seen && playing && !reduced) { demo.t = (demo.t || 0) + Math.min(0.1, (now - (last || now)) / 1000); frame(demo, demo.t); }
    last = now;
    if (playing && !reduced) raf = requestAnimationFrame(loop);
  }
  function play(on) {
    playing = on && !reduced; var b = $('calib-demo-pause');
    b.textContent = playing ? 'Pause' : 'Play'; b.setAttribute('aria-pressed', playing ? 'false' : 'true');
    if (playing && !raf) { last = 0; raf = requestAnimationFrame(loop); }
  }

  /* ───────── shown before the calibration starts (calibrate.js) ───────── */
  function show(i) {
    var box = $('calib-demo'); if (!box || !C.proj) return;
    camera = i || 0; wanted = true; box.hidden = false;
    reduced = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    $('calib-demo-pause').hidden = reduced;
    var info = C.armOf(C.proj.arm), accent = cssv(box, '--accent', '#1B3AFF'), ok = cssv(box, '--ok', '#22903A');
    if (demo && demo.model === info.model && demo.accent === accent) { demo.t = 0; start(); return; }
    var mine = {}; show.pending = mine;
    Promise.all([C.loadArmData(info.model), handFromCamera(camera)]).then(function (r) {
      if (show.pending !== mine || !wanted) return;
      if (demo) { demo.renderer.dispose(); }
      demo = build(box, info.model, r[0], info, r[1], accent, ok);
      if (!demo) { $('calib-demo-say').textContent = 'The arm looks at the board from about ten sides; then the lens and the camera\'s place are solved.'; return; }
      demo.t = 0; start();
    }).catch(function () { box.hidden = true; });
  }
  function start() {
    if (reduced) { frame(demo, demo.timeline ? still(demo) : 0); $('calib-demo-count').textContent = 'Shots 10 of 10, then the lens and the camera\'s place are solved'; return; }
    frame(demo, demo.t || 0); play(true);
  }
  function still(d) { var t = 0; for (; t < d.timeline.total; t += 0.05) { var s = d.timeline.at(t); if (s.phase === 'shot' && s.shots === 5) return t + 0.04; } return 0; }
  function hide() {
    wanted = false; show.pending = null; var box = $('calib-demo'); if (box) box.hidden = true;
    if (raf) { cancelAnimationFrame(raf); raf = 0; } playing = false;
  }
  document.addEventListener('visibilitychange', function () { if (!document.hidden && wanted && playing && !raf) { last = 0; raf = requestAnimationFrame(loop); } });
  var pauseBtn = document.getElementById('calib-demo-pause');
  if (pauseBtn) pauseBtn.addEventListener('click', function () { play(!playing); });
  tulip.calibDemo = {
    show: show, hide: hide, shown: function () { return wanted; },
    // for checks: the plan, the round's state and length, and one frame at a time in the round (it pauses)
    plan: function () { return demo && demo.plan; }, at: function (t) { return demo && demo.timeline ? demo.timeline.at(t) : null; },
    total: function () { return demo && demo.timeline ? demo.timeline.total : 0; },
    seek: function (t) { if (!demo) return null; play(false); demo.t = t; frame(demo, t); return demo.timeline ? demo.timeline.at(t) : null; },
  };
})();
