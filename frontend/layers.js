/* Three layers over the 3D view. Two are read from DimOS's planner module (never from the simulator):
   - what the planner believes is in the way: the obstacles of its planning world (door_obstacles), as amber
     outlines with their ids, clearly not the simulated objects themselves. Off by default.
   - how it means to grasp: the grasp provider's ranked proposals the planner was given to show (door_grasps),
     drawn as DimOS's viser scene draws them (an approach axis and the closing axis across it, best first).
   The third is the camera's:
   - live objects: the Perception list's things, found in the camera's newest picture about once a second while the
     header's Objects button is on (the perception module's peek: read only, nothing goes to the planner or the
     agent). Each is drawn where it stands: a ring on the table around its foot, a line up to its top, its name and
     score, in its row's colour. Off by default and off again on a new project: each look runs the detector and the
     masks on the GPU. Waits while the agent works (its own looks go first) and while the page is hidden. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, T = C.T, rpc = tulip.rpc;
  if (!T) return;
  var W = null, obsG = null, graspG = null, liveG = null, busy = false;
  var L = tulip.layers = { on: false, obstacles: [], perception: {}, grasps: [], seq: -1, frame: 'world', error: null };
  var AMBER = 0xffb53d, APPROACH = 0.05, HALF = 0.02, DRAW_LIMIT = 20, EMPHASIS = 3;   // glyph sizes and limits as in dimos/manipulation/visualization/viser/scene.py
  var LIVE_MS = 1000, LIVE_INK = ['#3CC8FF', '#FF7AD9', '#FFD23C', '#B48CFF', '#FFFFFF', '#9BE7FF'];   // a look at most once a second; one colour per row of the list (not the best grasp's green, nor the obstacles' amber)
  var O = tulip.liveObjects = { on: false, busy: false, things: [], words: [], at: 0, ms: null, why: null, looks: 0 };

  function label(text, color) {
    var cv = document.createElement('canvas'), c = cv.getContext('2d'); c.font = '600 28px Inter, Arial, sans-serif';
    cv.width = Math.ceil(c.measureText(text).width) + 20; cv.height = 40; c = cv.getContext('2d'); c.font = '600 28px Inter, Arial, sans-serif';
    c.fillStyle = 'rgba(0,0,0,.72)'; c.fillRect(0, 0, cv.width, cv.height); c.fillStyle = color; c.textBaseline = 'middle'; c.fillText(text, 10, 21);
    var s = new T.Sprite(new T.SpriteMaterial({ map: new T.CanvasTexture(cv), depthTest: false, transparent: true, fog: false, toneMapped: false })); s.scale.set(cv.width / 40 * 0.022, 0.022, 1); s.renderOrder = 5; return s;
  }
  function clear(g) { while (g.children.length) { var o = g.children.pop(); o.traverse(function (n) { if (n.geometry) n.geometry.dispose(); if (n.material) { if (n.material.map) n.material.map.dispose(); n.material.dispose(); } }); } }
  function shortId(id) { return String(id).replace(/^object_/, '').slice(0, 6); }

  function drawObstacles() {
    if (!obsG) return; clear(obsG); obsG.visible = L.on; if (!L.on) return;
    L.obstacles.forEach(function (o) {
      var g = new T.Group(), d = o.dimensions || [], geo;
      if (o.type === 'sphere') geo = new T.SphereGeometry(d[0] || 0.02, 16, 12);
      else if (o.type === 'cylinder') { geo = new T.CylinderGeometry(d[0] || 0.02, d[0] || 0.02, d[1] || 0.02, 20); geo.rotateX(Math.PI / 2); }
      else geo = new T.BoxGeometry(Math.max(d[0] || 0.01, 0.002), Math.max(d[1] || 0.01, 0.002), Math.max(d[2] || 0.01, 0.002));
      var fill = new T.Mesh(geo, new T.MeshBasicMaterial({ color: AMBER, transparent: true, opacity: 0.16, depthWrite: false, fog: false, toneMapped: false }));
      var edge = new T.LineSegments(new T.EdgesGeometry(geo), new T.LineBasicMaterial({ color: AMBER, fog: false, toneMapped: false }));
      var body = new T.Group(); body.add(fill); body.add(edge); body.position.fromArray(o.center || [0, 0, 0]); g.add(body);
      var tag = label(shortId(o.id), '#ffb53d'); tag.position.set((o.center || [0, 0, 0])[0], (o.center || [0, 0, 0])[1], (o.center || [0, 0, 0])[2] + Math.max(d[2] || 0.02, 0.02) / 2 + 0.03); g.add(tag);
      g.position.fromArray(o.position); g.quaternion.fromArray(o.orientation); g.userData = { id: o.id, type: o.type, dimensions: d };
      obsG.add(g);
    });
  }
  function rankColor(rank, total) { var t = total <= 1 ? 0 : rank / (total - 1); return new T.Color((60 + (255 - 60) * t) / 255, (220 + (160 - 220) * t) / 255, 60 / 255); }
  function drawGrasps() {
    if (!graspG) return; clear(graspG);
    var drawn = L.grasps.slice(0, DRAW_LIMIT);
    drawn.forEach(function (c, rank) {
      var g = new T.Group(), col = rankColor(rank, drawn.length), best = rank === 0;
      var geo = new T.BufferGeometry(); geo.setAttribute('position', new T.Float32BufferAttribute([0, 0, -APPROACH, 0, 0, 0, 0, -HALF, 0, 0, HALF, 0], 3));
      g.add(new T.LineSegments(geo, new T.LineBasicMaterial({ color: col, fog: false, toneMapped: false, depthTest: !best, transparent: true, opacity: rank < EMPHASIS ? 1 : 0.6 })));
      if (best) {   // the best one is marked: a ball at the grasp point, a ring across the closing axis
        g.add(new T.Mesh(new T.SphereGeometry(0.0045, 12, 10), new T.MeshBasicMaterial({ color: col, fog: false, toneMapped: false, depthTest: false })));
        var ring = new T.Mesh(new T.TorusGeometry(HALF, 0.0012, 8, 40), new T.MeshBasicMaterial({ color: col, fog: false, toneMapped: false, depthTest: false })); g.add(ring);
      }
      if (rank < EMPHASIS) { var tag = label((best ? 'best ' : '#' + rank + ' ') + c.score.toFixed(3), best ? '#3cdc3c' : '#ffffff'); tag.position.set(0, 0, -APPROACH - 0.012 - rank * 0.024); g.add(tag); }
      g.position.fromArray(c.position); g.quaternion.fromArray(c.orientation); g.userData = { rank: rank, score: c.score, best: best };
      g.renderOrder = best ? 4 : 3; graspG.add(g);
    });
  }
  function low(w) { return String(w).toLowerCase(); }
  function liveInk(name) { var i = O.words.map(low).indexOf(low(name)); return LIVE_INK[(i < 0 ? O.words.length : i) % LIVE_INK.length]; }
  function drawLive() {
    if (!liveG) return; clear(liveG); liveG.visible = O.on;
    if (!O.on) return;
    O.things.forEach(function (t) {
      var ink = liveInk(t.name), col = new T.Color(ink), g = new T.Group(), p = t.position;
      var foot = t.foot || [p[0], p[1], p[2] - 0.03], top = t.foot && t.height ? t.foot[2] + t.height : p[2], r = t.width ? t.width / 2 : 0.025;
      function m() { return new T.MeshBasicMaterial({ color: col, fog: false, toneMapped: false, depthTest: false, transparent: true }); }
      var ring = new T.Mesh(new T.TorusGeometry(r, 0.0016, 8, 48), m()); ring.position.set(foot[0], foot[1], foot[2] + 0.002); g.add(ring);
      var geo = new T.BufferGeometry(); geo.setAttribute('position', new T.Float32BufferAttribute([foot[0], foot[1], foot[2], foot[0], foot[1], top], 3));
      g.add(new T.LineSegments(geo, new T.LineBasicMaterial({ color: col, fog: false, toneMapped: false, depthTest: false, transparent: true })));
      var ball = new T.Mesh(new T.SphereGeometry(0.005, 12, 10), m()); ball.position.set(foot[0], foot[1], top); g.add(ball);
      var tag = label(t.name + ' ' + t.score.toFixed(2), ink); tag.position.set(foot[0], foot[1], top + 0.025); g.add(tag);
      g.renderOrder = 5; g.userData = { name: t.name, score: t.score, fitted: !!t.fitted }; liveG.add(g);
    });
  }
  function liveTick() {
    if (!O.on || O.busy || !W || document.hidden || !tulip.ready || !tulip.mods().peek || C.agentBusy) return;
    if (Date.now() - O.at < LIVE_MS) return;
    O.words = tulip.lookFor ? tulip.lookFor().slice() : [];
    if (!O.words.length) { O.things = []; O.why = 'the Perception list is empty'; drawLive(); ui(); return; }
    O.busy = true; O.at = Date.now();
    rpc('peek', 'peek', [O.words]).then(function (r) {
      O.looks++; O.ms = r.ms == null ? null : r.ms; O.why = r.ok ? null : (r.why || 'no answer');
      if (r.ok) O.things = r.things || [];
      drawLive();
    }, function (e) { O.why = e.message; }).then(function () { O.busy = false; ui(); });
  }
  /** Live objects on or off: off stops the looks and takes the drawings away. */
  O.set = function (on) { O.on = !!on; O.things = []; O.why = null; O.at = 0; drawLive(); ui(); liveTick(); };
  /** For checks only: draw these things as if a look had found them (the layer must be on). */
  O.show = function (things, words) { O.things = things || []; O.words = words || O.words; O.looks = Math.max(O.looks, 1); drawLive(); ui(); };

  /** What is drawn, read back from the scene: for checks, and for nothing else. */
  L.report = function () {
    function arr(g) { return g ? g.children.map(function (o) { return Object.assign({ position: o.position.toArray(), orientation: o.quaternion.toArray(), visible: g.visible && o.visible }, o.userData); }) : []; }
    return { obstacles: L.on ? arr(obsG) : [], grasps: arr(graspG), live: O.on ? arr(liveG) : [] };
  };

  function ui() {
    var b = $('obs-toggle'); b.setAttribute('aria-pressed', String(L.on)); $('obs-sync').hidden = $('obs-clear').hidden = !L.on;
    var p = L.perception || {};
    $('view-sub').textContent = (tulip.real === 'real' ? "the real arm's joint states" : tulip.cameraOnly ? 'stand-in arm: no real arm is connected' : tulip.real ? 'mock joint states' : 'MuJoCo state') + (L.on ? ' · planner: ' + L.obstacles.length + (L.obstacles.length === 1 ? ' obstacle' : ' obstacles') + (p.cached != null ? ', ' + p.cached + ' scanned' : '') : '') + (L.grasps.length ? ' · ' + L.grasps.length + ' grasp proposals' : '');
    $('obs-sync').disabled = !p.cached;
    var lb = $('live-objs'); lb.hidden = !tulip.mods().peek; lb.setAttribute('aria-pressed', String(O.on));
    if (O.on) $('view-sub').textContent += ' · objects: ' + (O.why ? O.why : !O.looks ? 'looking…' : O.things.length ? O.things.map(function (t) { return t.name; }).join(', ') : 'none seen') + (O.ms != null && !O.why ? ' (' + O.ms + ' ms)' : '');
  }
  function poll() {
    if (busy || !tulip.ready || !tulip.mods().planner || !W) return;
    busy = true;
    var jobs = [rpc('planner', 'door_grasps', []).then(function (g) {
      if (g.seq !== L.seq || g.grasps.length !== L.grasps.length) { L.seq = g.seq; L.grasps = g.grasps; L.frame = g.frame; drawGrasps(); }
    })];
    if (L.on) jobs.push(rpc('planner', 'door_obstacles', []).then(function (o) {
      var key = JSON.stringify(o.obstacles); L.perception = o.perception || {};
      if (key !== L._key) { L._key = key; L.obstacles = o.obstacles; drawObstacles(); }
    }));
    Promise.all(jobs).then(function () { L.error = null; }, function (e) { L.error = e.message; }).then(function () { busy = false; ui(); });
  }
  L.refresh = function () { busy = false; poll(); };
  L.set = function (on) { L.on = !!on; L._key = null; if (!L.on) { L.obstacles = []; } drawObstacles(); ui(); L.refresh(); };

  $('obs-toggle').addEventListener('click', function () { L.set(!L.on); });
  $('live-objs').addEventListener('click', function () { O.set(!O.on); });
  // the stock module's own call: "Sync cached perception objects into the planning world"
  $('obs-sync').addEventListener('click', function () { rpc('planner', 'refresh_obstacles', []).then(L.refresh, function (e) { C.notify('The planner did not take the scanned objects', e.message); }); });
  $('obs-clear').addEventListener('click', function () { rpc('planner', 'door_clear_obstacles', []).then(L.refresh, function () {}); });
  $('grasp-btn').addEventListener('click', function () {
    var anchor = $('grasp-btn');
    (tulip.mods().planner && tulip.ready ? rpc('planner', 'door_detections', []) : Promise.resolve([])).catch(function () { return []; }).then(function (list) {
      C.openMenu(anchor, function (m) {
        m.appendChild(el('span', 'hd', 'Grasp proposals'));
        if (!tulip.mods().grasps) m.appendChild(el('span', 'muted', 'The pick skills are not in this run (no camera, or one that has to be calibrated first): no grasp provider to ask.'));
        else if (!list.length) m.appendChild(el('span', 'muted', 'Nothing scanned yet. Ask the agent what it sees, then choose an object here.'));
        else list.forEach(function (d) {
          var b = C.item(m, 'Show for ' + d.name, function () {
            rpc('grasps', 'preview_grasps', [d.object_id]).then(function (r) { L.asked = { object_id: d.object_id, name: d.name, result: r }; if (!r.ok) C.notify('No grasp proposals', r.error || ''); L.refresh(); }, function (e) { C.notify('No grasp proposals', e.message); });
          }, '', shortId(d.object_id));
          b.dataset.object = d.object_id; b.dataset.name = d.name;
        });
        if (L.grasps.length) C.item(m, 'Clear', function () { rpc('grasps', 'clear_grasps', []).then(L.refresh, function () {}); }).dataset.act = 'clear';
      });
    });
  });

  var before = tulip.onWorld;
  tulip.onWorld = function (world) {
    if (before) before(world);
    W = world; obsG = new T.Group(); graspG = new T.Group(); liveG = new T.Group(); world.world.add(obsG); world.world.add(graspG); world.world.add(liveG); L._key = null; L.seq = -1; L.grasps = []; L.obstacles = []; drawObstacles(); drawLive(); ui();
  };
  tulip.onProject = (tulip.onProject || []).concat([function () { L.seq = -1; L._key = null; L.grasps = []; L.obstacles = []; drawGrasps(); drawObstacles(); O.on = false; O.things = []; O.looks = 0; drawLive(); ui(); }]);
  setInterval(poll, 800);
  setInterval(liveTick, 200);
  ui();
})();
