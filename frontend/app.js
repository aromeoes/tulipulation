/* Tulipulation: the page. One window: a top bar, a state band, a dock of panels around the 3D view.
   Everything shown is read from DimOS (through Desktop's gateways) or from the app's own server (api/...).
   Layout, look and the dock come from the approved mockup (dim-playground/mockup/workbench.html). */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var app = $('app');
  var cssv = function (n) { return getComputedStyle(app).getPropertyValue(n).trim(); };
  var T = window.THREE;
  var ICON = {
    eye: '<svg viewBox="0 0 16 16"><path d="M1.5 8s2.4-4.5 6.5-4.5S14.5 8 14.5 8s-2.4 4.5-6.5 4.5S1.5 8 1.5 8z"/><circle cx="8" cy="8" r="2"/></svg>',   // the Panels menu: a panel shown
    eyeOff: '<svg viewBox="0 0 16 16"><path d="M1.5 8s2.4-4.5 6.5-4.5S14.5 8 14.5 8s-2.4 4.5-6.5 4.5S1.5 8 1.5 8z"/><path d="M2.5 13.5l11-11"/></svg>',   // a panel hidden
    max: '<svg viewBox="0 0 16 16"><path d="M3 6V3h3M13 6V3h-3M3 10v3h3M13 10v3h-3"/></svg>',
    min: '<svg viewBox="0 0 16 16"><path d="M4 8h8"/></svg>',
    open: '<svg viewBox="0 0 16 16"><path d="M3.5 4.5h9v7h-9z"/><path d="M3.5 6.5h9"/></svg>',                  // a minimised panel: open it again
    unmax: '<svg viewBox="0 0 16 16"><path d="M6 3v3H3M10 3v3h3M6 13v-3H3M10 13v-3h3"/></svg>',                // a maximised panel: back to its place
    up: '<svg viewBox="0 0 16 16"><path d="M4.6 12.5h6.9a2.9 2.9 0 0 0 .4-5.8 4 4 0 0 0-7.7 1.1 2.4 2.4 0 0 0 .4 4.7z"/><path d="M8 11V7.6M6.6 9L8 7.6 9.4 9"/></svg>',
    done: '<svg viewBox="0 0 16 16"><path d="M4.6 12.5h6.9a2.9 2.9 0 0 0 .4-5.8 4 4 0 0 0-7.7 1.1 2.4 2.4 0 0 0 .4 4.7z"/><path d="M6.4 9.3l1.2 1.2 2.1-2.4"/></svg>',
    x: '<svg viewBox="0 0 16 16"><path d="M4 4l8 8M12 4l-8 8"/></svg>',
    play: '<svg viewBox="0 0 16 16"><path d="M5 3.5v9l7-4.5z"/></svg>',
    more: '<svg viewBox="0 0 16 16"><path d="M3.5 8h.01M8 8h.01M12.5 8h.01"/></svg>'
  };
  function fmt(s) { s = Math.max(0, Math.floor(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); }
  function slug(s) { return s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'task'; }
  function mb(bytes) { return bytes > 1e9 ? (bytes / 1e9).toFixed(2) + ' GB' : (bytes / 1e6).toFixed(1) + ' MB'; }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  /* ───────── talking to the app's server, Desktop's gateways and DimOS ───────── */
  function http(method, url, body) {
    return fetch(url, { method: method, headers: body === undefined ? {} : { 'content-type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) }).then(function (r) {
      return r.text().then(function (t) {
        var v; try { v = t ? JSON.parse(t) : null; } catch (e) { v = t; }
        if (!r.ok) { var err = new Error((v && (v.error || v.message || v.detail)) || (method + ' ' + url + ': ' + r.status)); err.status = r.status; err.body = v; throw err; }
        return v;
      });
    });
  }
  var api = { get: function (p) { return http('GET', 'api/' + p); }, post: function (p, b) { return http('POST', 'api/' + p, b || {}); }, put: function (p, b) { return http('PUT', 'api/' + p, b || {}); }, del: function (p) { return http('DELETE', 'api/' + p); } };
  var GW = '../../gateways/dimos/';
  // ids of the running blueprint's modules, by class (the gateway names them by lowercase class or instance name)
  var mods = {}, classes = {};
  // real hardware: told by what is running (DimOS's connection module for the arm), never assumed
  // (the B601-DM's and the OpenYAM's: generator.build_real)
  var REAL_CONNECTIONS = ['B601DMConnection', 'OpenYamConnection'];
  function realMode() { var k = Object.keys(classes).map(function (id) { return classes[id]; }); return k.some(function (c) { return REAL_CONNECTIONS.indexOf(c) >= 0; }) ? 'real' : k.indexOf('MockJointConnection') >= 0 ? 'mock' : ''; }
  function findModules() {
    return http('GET', GW + 'active/modules').then(function (r) {
      mods = {}; classes = {};
      (r.modules || []).forEach(function (m) {
        var rp = (m.rpcs || []).map(function (x) { return x.name; });
        function has(n) { return rp.indexOf(n) >= 0; }
        classes[m.id] = m['class'];
        if (has('set_estop')) mods.control = m.id;
        if (has('plan_to_joints')) mods.planner = m.id;
        if (has('go_home') && has('move_to_joints')) mods.skills = m.id;
        if (has('pick_object')) mods.pick = m.id;
        // the run's real wrist camera: the OAK, or a USB camera through DimOS's WebcamModule (the OpenYAM's own)
        if (has('oak_status') || m['class'] === 'WebcamModule') mods.oak = m.id;
        if (has('motor_temperatures')) mods.motors = m.id;
        // the real OpenYAM's motors as they report themselves on its CAN bus (motor_health.py; the Motors panel)
        if (has('motor_health')) mods.motorHealth = m.id;
        if (has('teach_now')) mods.teach = m.id;
        if (has('preview_grasps')) mods.grasps = m.id;
        if (has('get_detected_objects')) mods.scene = m.id;
        if (has('scene_path')) mods.sim = m.id;
        if (m['class'] === 'EpisodeMonitorModule') mods.episodes = m.id;
        if (has('calibration_capture')) mods.calibration = m.id;
        if (has('camera_views')) mods.cameras = m.id;
        if (has('tulip_agent_status')) mods.agent = m.id;
        if (has('try_words')) mods.tester = m.id;
        if (has('peek')) mods.peek = m.id;   // the 3D view's live objects (layers.js)
      });
      return mods;
    });
  }
  /** Call an RPC of a running module; resolves with its result, rejects with what DimOS said. */
  function rpc(which, name, args, kwargs) {
    var id = mods[which] || which;
    return http('POST', GW + 'active/modules/' + encodeURIComponent(id) + '/rpcs/' + encodeURIComponent(name), { args: args || [], kwargs: kwargs || {} }).then(function (r) {
      if (r && r.ok === false) throw new Error(r.error || (name + ' failed'));
      return r ? r.result : null;
    });
  }
  function notify(title, body, kind) { return http('POST', '../../gateways/desktop/ui/notifications', { title: title, body: body, kind: kind || 'warn' }).catch(function () {}); }
  var bus = null;
  var busReady = new Promise(function (res) { if (window.tulipBus) res(window.tulipBus); else window.addEventListener('tulip-bus', function () { res(window.tulipBus); }); }).then(function (b) { bus = b; return b; });

  /* ───────── data ───────── */
  var SIMINFO = null;   // how this server simulates: {gpu, camera_hz}
  var DETECTORS = [];   // DimOS's detectors as a project setting. What a project looks for is never a list of the page's: see lookFor()
  var ARMS = [], CAMCAT = [], PROJECTS = [], SCENE = { tag: { position: [0.17, -0.21, 0.001] } }, WRIST = {}, TABLEM = [];
  var MOUNTS = ['Wrist', 'Front', 'Side', 'Top'];
  // where a camera sits: on the gripper (centimetres from the fingertips, tilt relative to looking along the gripper)
  // or fixed (centimetres from the arm's base; pan 0 looks the way the arm faces)
  function defMount(i, arm) { var m = i === 0 ? WRIST[arm || (proj && proj.arm) || 'b601'] : TABLEM[Math.min(i, 3)]; return Object.assign({}, m || { parent: 'table', fwd: 95, left: 0, up: 42, tilt: 30, pan: 180, roll: 0 }); }
  /* A camera panel's header in the room it has: "Wrist camera  OAK-D S2 (simulated)", then without the bracket, then
     without the camera's name, then "Wrist" alone; never a name cut to "OA…". The whole text stays in the header's
     tooltip, and the whole title in the title's data-full (other code reads the title from there). */
  function camHead(i, name, how) {
    var sub = $('camsub' + i), title = $('camt' + i), head = sub.parentNode, full = title.dataset.full = camTitle(i);
    sub._says = [[full, name + ' (' + how + ')'], [full, name], [full, ''], [full.replace(/ camera$/, ''), '']]; head.dataset.own = full + ' · ' + name + ' (' + how + ')'; if (!/^Restore /.test(head.title)) head.title = head.dataset.own;   // the header's own words; a minimised panel's header says Restore instead
    if (!head._fits && window.ResizeObserver) { head._fits = new ResizeObserver(function () { fitHead(sub, title); }); head._fits.observe(head); }
    fitHead(sub, title);
  }
  function fitHead(sub, title) {
    var says = sub._says || [], head = sub.parentNode, fits = function () { return title.scrollWidth <= title.clientWidth + 0.5 && (sub.hidden || sub.scrollWidth <= sub.clientWidth + 0.5); };
    head.classList.remove('tight');
    for (var k = 0; k < says.length; k++) {
      title.textContent = says[k][0]; sub.textContent = says[k][1]; sub.hidden = !says[k][1];
      if (fits()) return;
    }
    head.classList.add('tight');   // the narrowest a column gets (200 px): the header's parts move closer together
  }
  function camTitle(i) { var m = proj && proj.cameras[i] && proj.cameras[i].mount; return (m ? (m.parent === 'gripper' ? 'Wrist' : i === 0 ? 'Fixed' : MOUNTS[i]) : MOUNTS[i]) + ' camera'; }
  var draft = { arm: 'b601', cams: ['oak'] }, draftTouched = false;
  /* A new project starts with the hardware plugged into this computer (the owner's ask, 2026-12-14): the arm the
     server found (api/state, hardware.scan) and the cameras it found, and nothing that is not there. With nothing
     plugged in the form keeps its simulated default. Once the person picks an arm or a camera, theirs stays. */
  function adoptDetected() {
    if (draftTouched || !ARMS.length) return false;
    var arm = ARMS.find(function (a) { return a.found && a.real; }), cams = (CAMCAT || []).filter(function (c) { return c.found; }).map(function (c) { return c.id; }).slice(0, 4);
    if (!arm && !cams.length) return false;
    var next = { arm: arm ? arm.id : draft.arm, cams: cams };
    if (next.arm === draft.arm && next.cams.join() === draft.cams.join()) return false;
    draft = next; return true;
  }
  var proj = null, tasks = [], cur = 0;
  function camOf(t) { return CAMCAT.find(function (c) { return c.id === t; }) || { id: t, name: t }; }
  function armOf(id) { return ARMS.find(function (a) { return a.id === id; }) || { id: id, name: id }; }
  function loadCatalog() {
    return api.get('state').then(function (s) {
      ARMS = s.arms; CAMCAT = s.cameras; PROJECTS = s.projects; SCENE = s.scene; SIMINFO = s.sim || null; tulip.sim = SIMINFO; DETECTORS = s.detectors || []; if (!npSeeing && DETECTORS.length) newSeeing(); tulip.scene = s.scene; WRIST = s.wrist_mount; TABLEM = s.table_mounts; if (bus) bus.setDomain(s.domain); else busReady.then(function (b) { b.setDomain(s.domain); });
      tulip.blueprint = s.blueprint;
      if (adoptDetected() && $('arms').childElementCount) renderSetup();   // drawn already: redraw with what was found
      return s;
    });
  }

  /* ───────── asset loading ───────── */
  function getJSON(u) { return fetch(u).then(function (r) { if (!r.ok) throw new Error(u); return r.json(); }); }
  function unpack(m) { var s = atob(m.b64), u = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); m.b64 = null; return { meta: m, bin: u.buffer }; }
  var armCache = {};
  function loadArmData(id) { return armCache[id] || (armCache[id] = getJSON('assets/' + id + '.json').then(unpack)); }
  function geomOf(g, bin) {
    var geo = new T.BufferGeometry();
    geo.setAttribute('position', new T.BufferAttribute(new Float32Array(bin.slice(g.v, g.v + g.nv * 12)), 3));
    geo.setAttribute('normal', new T.BufferAttribute(new Int8Array(bin.slice(g.n, g.n + g.nv * 3)), 3, true));
    geo.setIndex(new T.BufferAttribute(g.i32 ? new Uint32Array(bin.slice(g.i, g.i + g.ni * 4)) : new Uint16Array(bin.slice(g.i, g.i + g.ni * 2)), 1));
    if (g.c != null) {
      var src = new Uint8Array(bin.slice(g.c, g.c + g.nv * 3)), lin = new Float32Array(src.length);
      for (var i = 0; i < src.length; i++) lin[i] = Math.pow(src[i] / 255, 2.2);
      geo.setAttribute('color', new T.BufferAttribute(lin, 3));
    }
    return geo;
  }
  function srgb(rgb) { return new T.Color(rgb[0], rgb[1], rgb[2]).convertSRGBToLinear(); }
  /** A robot from its converted URDF: a z-up group, joints you set by name. */
  function buildArm(data) {
    var m = data.meta, links = {}, joints = {}, mats = {};
    function linkOf(n) { return links[n] || (links[n] = new T.Group()); }
    m.geoms.forEach(function (g) {
      var key = g.color.join(','), lum = g.color[0] * 0.3 + g.color[1] * 0.6 + g.color[2] * 0.1;
      var plain = key === '0.72,0.73,0.76'; if (plain) { g.color = [0.36, 0.38, 0.41]; lum = 0.38; }
      var mat = mats[key] || (mats[key] = new T.MeshStandardMaterial({ color: srgb(g.color), roughness: lum < 0.15 ? 0.5 : 0.42, metalness: plain ? 0.55 : lum > 0.6 && Math.abs(g.color[0] - g.color[2]) < 0.05 ? 0.75 : 0.15 }));
      var mesh = new T.Mesh(geomOf(g, data.bin), mat); mesh.castShadow = true; mesh.receiveShadow = true; linkOf(g.link).add(mesh);
    });
    m.joints.forEach(function (j) {
      var org = new T.Group(); org.position.fromArray(j.xyz); org.rotation.set(j.rpy[0], j.rpy[1], j.rpy[2], 'ZYX');
      var mv = new T.Group(); org.add(mv); mv.add(linkOf(j.child)); linkOf(j.parent).add(org);
      joints[j.name] = { j: j, node: mv, axis: new T.Vector3().fromArray(j.axis).normalize(), q: 0 };
    });
    function setQ(name, v) {
      var J = joints[name]; if (!J) return; J.q = v;
      if (J.j.type === 'prismatic') J.node.position.copy(J.axis).multiplyScalar(v); else if (J.j.type !== 'fixed') J.node.quaternion.setFromAxisAngle(J.axis, v);
      for (var k in joints) { var mm = joints[k].j.mimic; if (mm && mm.joint === name) setQ(k, v * mm.k + mm.b); }
    }
    var root = linkOf(m.base);
    var chain = m.chain.map(function (n) { return joints[n]; }).filter(function (J) { return J.j.type === 'revolute' || J.j.type === 'continuous'; });
    return { meta: m, root: root, links: links, joints: joints, chain: chain, setQ: setQ };
  }
  function studio(renderer) {
    // a small lit room, turned into an environment map: soft reflections without any image file
    var s = new T.Scene(), g = new T.BoxGeometry(1, 1, 1);
    var room = new T.Mesh(new T.BoxGeometry(10, 6, 10), new T.MeshBasicMaterial({ color: 0x1c1f24, side: T.BackSide })); s.add(room);
    [[0, 2.9, 0, 6, 0.05, 6, 3.2], [-4.9, 1, 1, 0.05, 2.5, 4, 2.2], [2, 0.5, -4.9, 5, 2, 0.05, 1.6], [4.9, 0, -1, 0.05, 1.5, 3, 1]].forEach(function (p) {
      var c = new T.Color(1, 0.97, 0.93).multiplyScalar(p[6]);
      var m = new T.Mesh(g, new T.MeshBasicMaterial({ color: c })); m.position.set(p[0], p[1], p[2]); m.scale.set(p[3], p[4], p[5]); s.add(m);
    });
    var pm = new T.PMREMGenerator(renderer), tex = pm.fromScene(s, 0.03).texture; pm.dispose(); return tex;
  }
  function tune(r) { r.outputEncoding = T.sRGBEncoding; r.toneMapping = T.ACESFilmicToneMapping; r.toneMappingExposure = 0.82; r.shadowMap.enabled = true; r.shadowMap.type = T.PCFSoftShadowMap; r.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2)); }

  /* ───────── project modal: arm cards with live previews ───────── */
  var pv = null;  // one small renderer draws every card
  function initPreviews() {
    if (!T) return;
    var c = document.createElement('canvas'), r;
    try { r = new T.WebGLRenderer({ canvas: c, antialias: true, alpha: true }); } catch (e) { return; }
    tune(r); r.setSize(300, 240, false);
    pv = { r: r, c: c, env: studio(r), cards: {}, hover: null };
    (function loop() {
      requestAnimationFrame(loop);
      if ($('setup').hidden) return;
      for (var id in pv.cards) {
        var k = pv.cards[id]; if (!k.arm) continue;
        var live = pv.hover === id;
        if (!live && k.drawn) continue;
        k.t = live ? k.t + 0.011 : k.t;
        k.arm.chain.forEach(function (J, i) {
          var lo = J.j.type === 'continuous' ? -3.1 : J.j.lower, hi = J.j.type === 'continuous' ? 3.1 : J.j.upper;
          var mid = (i === 1 || i === 2) && Math.abs(lo + hi) > 0.6 ? (lo + hi) * 0.3 : Math.max(lo, Math.min(hi, 0)), amp = Math.min(0.17, (hi - lo) * 0.07);
          var v = mid + amp * Math.sin(k.t * (i % 2 ? 2 : 1) + i * 0.9) * Math.min(1, k.t / 0.6) * (live ? 1 : 0);
          k.arm.setQ(J.j.name, Math.max(lo, Math.min(hi, v))); (k.q || (k.q = []))[i] = Math.max(lo, Math.min(hi, v));
        });
        k.draws = (k.draws || 0) + 1;
        if (!k.arm.chain.length && k.up) k.up.rotation.z = live ? Math.sin(k.t * 1.4) * 0.6 * Math.min(1, k.t / 0.6) : 0;
        pv.r.setClearColor(0x000000, 0); pv.r.render(k.scene, k.cam);
        var ctx = k.canvas.getContext('2d'); ctx.clearRect(0, 0, k.canvas.width, k.canvas.height); ctx.drawImage(pv.c, 0, 0, k.canvas.width, k.canvas.height);
        k.drawn = true; k.moved = k.moved || live;
        if (!k.shown) { k.shown = true; k.canvas.parentNode.classList.add('ready'); }
      }
    })();
  }
  function cardScene(id, model, canvas) {
    var k = { canvas: canvas, t: 0, drawn: false };
    pv.cards[id] = k;
    loadArmData(model).then(function (d) {
      var arm = buildArm(d), s = new T.Scene(); s.environment = pv.env; k.up = null;
      var up = new T.Group(); up.rotation.x = -Math.PI / 2; up.add(arm.root); s.add(up);
      var key = new T.DirectionalLight(0xffffff, 1.6); key.position.set(1.2, 2.2, 1.6); s.add(key); s.add(new T.HemisphereLight(0xffffff, 0x30343a, 0.35));
      var disc = new T.Mesh(new T.CircleGeometry(1, 48), new T.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.2 })); disc.rotation.x = -Math.PI / 2; s.add(disc);
      arm.chain.forEach(function (J, i) { var lo = J.j.lower, hi = J.j.upper; if ((i === 1 || i === 2) && Math.abs(lo + hi) > 0.6) arm.setQ(J.j.name, (lo + hi) * 0.3); });
      up.updateMatrixWorld(true);
      var sph = new T.Box3().setFromObject(up).getBoundingSphere(new T.Sphere()), ctr = sph.center;
      var cam = new T.PerspectiveCamera(30, 300 / 240, 0.05, 20), dist = sph.radius / Math.sin(T.MathUtils.degToRad(15)) * 0.92;
      cam.position.set(ctr.x + dist * 0.66, ctr.y + dist * 0.36, ctr.z + dist * 0.66); cam.lookAt(ctr);
      disc.scale.setScalar(sph.radius * 1.5);
      k.arm = arm; k.scene = s; k.cam = cam; k.up = up; k.drawn = false;
      var a = ARMS.find(function (x) { return x.model === model; }), dof = (a && a.dof) || d.meta.dof; if (!a || !/^arm:/.test(id)) return; a.reach = d.meta.reach;
      var dd = canvas.closest('.arm').querySelector('.d'); if (dd) { dd.textContent = dof + ' DOF · ' + Math.round(d.meta.reach * 100) * 10 + ' mm'; dd.classList.remove('skline', 'short'); }
    }).catch(function () { var dd = canvas.closest('.arm').querySelector('.d'); if (dd && /^arm:/.test(id)) { dd.textContent = 'model not available'; dd.classList.remove('skline', 'short'); } });
  }
  function preview(key, model, found) {
    var cv = document.createElement('canvas'); cv.width = 300; cv.height = 240;
    var pw = el('div', 'pvw'); pw.appendChild(cv); pw.appendChild(el('span', 'sk'));   // the skeleton over the slot until this model is drawn
    var tg = el('div', 'tags'); tg.appendChild(el('span', 'tagm', 'SIM'));
    if (found) { var rt = el('span', 'tagm real', 'REAL'); rt.title = 'Detected on this machine'; tg.appendChild(rt); }
    pw.appendChild(tg); if (pv) cardScene(key, model, cv); else pw.classList.add('ready');   // no 3D here: no model will come
    return pw;
  }
  function hover(node, key) {
    ['pointerenter', 'focus'].forEach(function (e) { node.addEventListener(e, function () { if (pv) pv.hover = key; }); });
    ['pointerleave', 'blur'].forEach(function (e) { node.addEventListener(e, function () { if (pv && pv.hover === key) { pv.hover = null; if (pv.cards[key]) { pv.cards[key].t = 0; pv.cards[key].drawn = false; } } }); });
  }
  function renderSetup() {
    if (pv) pv.cards = {};
    $('arms').innerHTML = '';
    ARMS.forEach(function (a) {
      var b = el('button', 'arm'); b.type = 'button'; b.dataset.arm = a.id; b.setAttribute('role', 'radio'); b.setAttribute('aria-checked', String(a.id === draft.arm));
      b.appendChild(preview('arm:' + a.id, a.model, a.found));
      var i = el('div', 'i'); i.appendChild(el('span', 'n', a.name)); i.appendChild(el('span', 'd' + (a.dof && a.reach ? '' : ' skline short'), a.dof && a.reach ? a.dof + ' DOF · ' + Math.round(a.reach * 100) * 10 + ' mm' : '\u00a0')); b.appendChild(i);
      b.addEventListener('click', function () { draft.arm = a.id; draftTouched = true; document.querySelectorAll('#arms .arm').forEach(function (x) { x.setAttribute('aria-checked', String(x === b)); }); summary(); });
      hover(b, 'arm:' + a.id); $('arms').appendChild(b);
    });
    $('cams').innerHTML = '';
    draft.cams.forEach(function (t, idx) {
      var c = camOf(t), card = el('div', 'arm camc'); card.tabIndex = 0; card.dataset.cam = c.id;
      if (c.model) card.appendChild(preview('cam:' + idx, c.model, c.found));
      else { var tg = el('div', 'tags'); tg.style.position = 'static'; tg.style.padding = '8px 8px 0'; tg.appendChild(el('span', 'tagm', 'SIM')); if (c.found) tg.appendChild(el('span', 'tagm real', 'REAL')); card.appendChild(tg); }
      var i = el('div', 'i'); i.appendChild(el('span', 'n', c.name)); i.appendChild(el('span', 'd', MOUNTS[idx].toLowerCase() + ' camera')); card.appendChild(i);
      var x = el('button', 'ib rm'); x.type = 'button'; x.innerHTML = ICON.x; x.setAttribute('aria-label', 'Remove ' + c.name); x.addEventListener('click', function () { draft.cams.splice(idx, 1); draftTouched = true; renderSetup(); }); card.appendChild(x);
      hover(card, 'cam:' + idx); $('cams').appendChild(card);
    });
    if (draft.cams.length < 4) {
      var add = el('button', 'arm add'); add.type = 'button'; add.id = 'cam-add'; add.appendChild(el('span', '', '+ Add camera'));
      add.addEventListener('click', function () { openMenu(add, function (m) { CAMCAT.forEach(function (c) { item(m, c.name, function () { draft.cams.push(c.id); draftTouched = true; renderSetup(); }, '', c.found ? 'detected' : 'simulation'); }); }); });
      $('cams').appendChild(add);
    }
    summary();
  }
  function summary() {
    var a = armOf(draft.arm), n = draft.cams.length;
    $('bpn').textContent = a.name + ' · ' + (n ? n + (n === 1 ? ' camera' : ' cameras') : 'no camera'); $('cam-hint').textContent = n ? n + ' added' : '';
  }
  function ago(t) {
    var s = Date.now() / 1000 - t, n = function (count, unit) { return count + ' ' + unit + (count === 1 ? '' : 's') + ' ago'; };
    if (s < 90) return 'just now'; if (s < 3600) return n(Math.round(s / 60), 'minute'); if (s < 86400) return n(Math.round(s / 3600), 'hour'); return n(Math.round(s / 86400), 'day');
  }
  function renderOpen() {
    var list = $('plist'); list.innerHTML = ''; list.removeAttribute('aria-busy');
    $('pcount').textContent = PROJECTS.length ? PROJECTS.length + (PROJECTS.length === 1 ? ' project' : ' projects') : '\u00a0';   // never empty: the heading's line keeps its height
    if (PROJECTS.length) { var head = el('div', 'hcols'); head.setAttribute('aria-hidden', 'true'); ['Name', 'Arm', 'Cameras', 'Last used', 'Last run'].forEach(function (t) { head.appendChild(el('span', '', t)); }); list.appendChild(head); }
    if (!PROJECTS.length) list.appendChild(el('div', 'hempty', 'No projects yet. Start a new one above: a project can run in simulation, so nothing needs to be plugged in.'));
    // most recently used first; each row opens its project (and asks where to run it when there is a choice)
    PROJECTS.slice().sort(function (a, b) { var ra = homeRun && homeRun.p.id === a.id ? 1 : 0, rb = homeRun && homeRun.p.id === b.id ? 1 : 0; return rb - ra || (b.opened_at || b.created_at || 0) - (a.opened_at || a.created_at || 0); }).forEach(function (p) {
      var b = el('button', 'prow'); b.type = 'button'; b.dataset.project = p.id; b.setAttribute('role', 'listitem');
      var isCur = proj && proj.id === p.id, isRun = !!(homeRun && homeRun.p.id === p.id), cams = p.cameras.length ? p.cameras.map(function (c) { return camOf(c.type).name; }).join(', ') : 'no camera';
      var mode = isCur ? 'open now' : isRun ? 'running' : p.last_mode === 'real' ? 'real hardware' : p.last_mode === 'camera' ? 'camera only' : p.last_mode === 'sim' ? 'simulation' : 'not run yet';
      b.appendChild(el('b', '', p.name));
      b.appendChild(el('span', 'c-arm', armOf(p.arm).name)); b.appendChild(el('span', 'c-cams', cams));
      b.appendChild(el('span', 'c-used', p.opened_at ? ago(p.opened_at) : 'never'));
      var m = el('span', isCur ? 'c-mode cur' : isRun ? 'c-mode run' : 'c-mode', mode); m.dataset.mode = isRun || isCur ? '' : p.last_mode === 'real' ? 'real' : p.last_mode || ''; b.appendChild(m);
      b.title = p.name + ' · ' + armOf(p.arm).name + ' · ' + cams + ' · ' + p.tasks.length + (p.tasks.length === 1 ? ' task' : ' tasks') + ' · ' + (p.episodes || 0) + ((p.episodes || 0) === 1 ? ' episode' : ' episodes');
      b.addEventListener('click', function () { if (isCur) { resetSetupFooter(); $('setup').hidden = true; } else openOther(p); });
      list.appendChild(b);
    });
  }
  /* A project that is running while the home shows. On arriving at the app it is announced with a five second
     countdown and then joined ("Open now" joins at once, "Stay here" or doing anything else on the home cancels).
     After that it stays at the top with Open and Stop. Joining never starts or stops anything. */
  var homeRun = null;
  function runMode(act) { var r = act && act.real; return !r ? 'sim' : r.connection !== 'mock' ? 'real' : r.camera_only ? 'camera' : 'mock'; }
  var MODE_WORDS = { sim: 'SIMULATION', camera: 'CAMERA ONLY', mock: 'MOCK CONNECTION', real: 'REAL' };
  function runFor(st) { var t = Date.parse(st.startedAt || (st.launch && st.launch.startedAt) || ''); if (!t) return ''; var s = Math.max(0, (Date.now() - t) / 1000); return s < 90 ? 'for ' + Math.round(s) + ' s' : s < 5400 ? 'for ' + Math.round(s / 60) + ' min' : 'for ' + (s / 3600).toFixed(1) + ' h'; }
  /* Whose run it is, as the server says (api/run): a run that carries a token was launched by the app's own checks or
     tools. A person's page never joins such a run by itself: the home says that a check is running and offers to
     take it over. A page of the checks carries the same token and sees its own runs as before. */
  function myToken() { return window.__tulipChecks ? String(window.__tulipChecks) : null; }
  function byChecks(run) { return !!(run && run.launched_by) && run.launched_by !== myToken(); }
  /* This page is in the running project: said to the server when it joins and while it stays. Without the run's token
     that makes the run a person's, and the checks stop before their next action. */
  function present() { return api.post('present', { by: myToken() }).catch(function () {}); }
  setInterval(function () { if (tulip.ready) present(); }, 4000);
  function showRun(p, st, act, countdown, foreign) {
    var mode = runMode(act), same = homeRun && homeRun.p.id === p.id;
    if (!same) { stopCount(); homeRun = { p: p, mode: mode, timer: 0, left: 0, counting: false }; }
    homeRun.st = st; homeRun.mode = mode; homeRun.foreign = !!foreign;
    if (foreign) { stopCount(); countdown = false; }      // a check's run is never opened by a countdown
    $('hrun').dataset.by = foreign ? 'checks' : ''; $('hrun-lead').textContent = foreign ? 'An automated check is running' : 'Running now'; $('hrun-note').hidden = !foreign;
    $('hrun').hidden = false; $('hrun').dataset.mode = mode;
    $('hrun-name').textContent = p.name; $('hrun-arm').textContent = armOf(p.arm).name; $('hrun-for').textContent = runFor(st);
    $('hrun-mode').textContent = MODE_WORDS[mode]; $('hrun-mode').classList.toggle('real', mode === 'real');
    if (countdown && !same) {
      homeRun.counting = true; homeRun.left = 5; $('hrun').dataset.count = 'on';
      $('hrun-stay').hidden = false; $('hrun-stop').hidden = true; $('hrun-open').textContent = 'Open now';
      var tick = function () { if (!homeRun || !homeRun.counting) return; $('hrun-count').textContent = 'Opening in ' + homeRun.left + '…'; if (homeRun.left <= 0) { openRun(); return; } homeRun.left--; homeRun.timer = setTimeout(tick, 1000); };
      tick();
    } else if (!homeRun.counting) settled();
    if (!$('pane-open').hidden) renderOpen();
  }
  function settled() { delete $('hrun').dataset.count; $('hrun-count').textContent = ''; $('hrun-stay').hidden = true; $('hrun-stop').hidden = false; $('hrun-open').textContent = homeRun && homeRun.foreign ? 'Take over' : 'Open'; }
  function stopCount() { if (homeRun) { clearTimeout(homeRun.timer); homeRun.counting = false; } }
  function stayHere() { if (!homeRun || !homeRun.counting) return; stopCount(); settled(); }
  function hideRun() { stopCount(); homeRun = null; $('hrun').hidden = true; if (!$('pane-open').hidden && !$('setup').hidden) renderOpen(); }
  function openRun() { if (!homeRun) return; var p = homeRun.p; stopCount(); homeRun = null; $('hrun').hidden = true; present();   // joining makes the run this page's: a person's, unless the page carries the run's token
    if (followCount && followCount.id === p.id) tulip.followed = { id: p.id, why: followCount.why, at: Date.now() }; followCount = null; startLaunch(p, { attach: true }); }   // joining: nothing is started or stopped
  $('hrun-open').addEventListener('click', openRun);
  $('hrun-stay').addEventListener('click', stayHere);
  // doing anything else on the home is an answer too: the countdown stops
  ['pointerdown', 'keydown', 'wheel', 'focusin'].forEach(function (kind) {
    $('setup').addEventListener(kind, function (e) { if (homeRun && homeRun.counting && !e.target.closest('#hrun')) stayHere(); }, { passive: true, capture: true });
  });
  /* Stopping it from the home, or opening another project while it runs, asks first with the words of leaving a project. */
  function stopWords(mode, name) { return mode === 'real' ? 'The real arm is connected. Stopping ' + name + ' switches the motors off and the arm DROPS from where it is (it has no brakes). Bring it to rest first, in the project: Home folds it.' : name + ' stops: its blueprint ends and the arm holds. Saved recordings stay in the project.'; }
  $('hrun-stop').addEventListener('click', function () {
    if (!homeRun) return;
    $('leave-h').textContent = 'Stop ' + homeRun.p.name + '?'; $('leave-say').textContent = stopWords(homeRun.mode, homeRun.p.name);
    $('leave-yes').textContent = 'Stop project'; $('leave').dataset.then = 'stop-run'; $('leave').hidden = false; $('leave-no').focus();
  });
  function openOther(p) {
    if (!homeRun || homeRun.p.id === p.id) { if (homeRun) openRun(); else openChoice(p); return; }
    $('leave-h').textContent = 'Open ' + p.name + '?'; $('leave-say').textContent = (homeRun.foreign ? 'An automated check is running ' + homeRun.p.name + '. Opening ' + p.name + ' stops the check. ' : homeRun.p.name + ' is running. Opening ' + p.name + ' stops it. ') + stopWords(homeRun.mode, homeRun.p.name);
    $('leave-yes').textContent = 'Stop it and open ' + p.name; $('leave').dataset.then = 'open-other'; openOther.p = p; $('leave').hidden = false; $('leave-no').focus();
  }

  function tab(which) {
    var nw = which === 'new'; $('setup').dataset.view = nw ? 'new' : 'list'; $('setup').dataset.state = 'home';
    $('tab-new').setAttribute('aria-selected', String(nw)); $('tab-open').setAttribute('aria-selected', String(!nw));   // the two were tabs once; the state is still read from here
    $('pane-new').hidden = !nw; $('pane-open').hidden = nw; $('launch').hidden = !nw; $('bpn').hidden = !nw;
    if (nw) { if (pv) for (var id in pv.cards) pv.cards[id].drawn = false; if (!$('setup').hidden) $('pname').focus(); }
    else if (tab.fresh) { tab.fresh = false; renderOpen(); }           // the list was loaded a moment ago (the first screen): drawn once, as it is
    else { renderOpen(); loadCatalog().then(renderOpen); }
  }
  $('tab-new').addEventListener('click', function () { tab('new'); }); $('tab-open').addEventListener('click', function () { tab('open'); });

  /* ───────── starting a project: its blueprint is launched by Desktop's Launcher; progress is read from the launch ───────── */
  var launchRun = 0, launched = false, askReal = function () {};
  // what the launch output says as the blueprint comes up, in order; the bar is the share of these seen
  var STAGES = [
    ['Starting DimOS', /Starting DimOS|^\$ dimos /m],
    ['Building the blueprint', /Building the blueprint/],
    ['Starting the modules', /Starting the modules|Worker pool started/],
    ['Opening the bench scene', /MujocoSimModule started|sim loop started/],
    ['Starting the arm and its controller', /ControlCoordinator started/],
    ['Starting the planner', /ManipulationModule started/],
    ['Loading perception', /detector loaded|ObjectSceneRegistration.*started/],
    ['Ready', /Blueprint started/]
  ];
  function cleanOutput(out) { return (out || '').replace(/\r/g, '\n').split('\n').filter(function (l) { return l && l.indexOf('Downloading') < 0 && l.indexOf('\u001b[K') < 0; }); }
  /* Every launch and relaunch shows in the launch overlay: the workbench stays behind it, the launch's own output
     runs in it, and it clears by itself when the run is up. A failure stays there with its reason and the log. */
  var lastLaunch = null;   // what the overlay is showing: {p, opts}
  function launchFail(run, what) {
    if (run !== launchRun) return;
    tulip.launching = null;
    $('prog-st').textContent = ''; $('prog-st').appendChild(el('b', '', 'Could not start: ')); $('prog-st').appendChild(document.createTextNode(what));
    $('prog').dataset.failed = '1'; $('prog-bar').style.width = '0';
    var real = !!(lastLaunch && lastLaunch.opts && lastLaunch.opts.real === true);
    $('lov').hidden = false; $('lov-cancel').hidden = true; $('launch-again').hidden = false; $('launch-again').textContent = 'Back to projects';
    // a real connection is never tried again without the held confirmation: the way on is simulation, or back
    $('lov-again').hidden = !lastLaunch || real; $('lov-sim').hidden = !real;
    $('lov-h').textContent = lastLaunch ? 'Could not start ' + lastLaunch.p.name : 'Could not start';
  }
  function showProgress(p, opts) {
    opts = opts || {}; lastLaunch = p ? { p: p, opts: opts } : null;
    // While a launch runs this is all there is: the project being started and one Cancel. The project dialog is
    // closed, and everything behind the overlay (the Project button too) cannot be pointed at or focused.
    $('setup').hidden = true; $('modeask').hidden = true; $('lov').hidden = false; behind(true);
    $('launch-again').hidden = true; $('lov-again').hidden = true; $('lov-sim').hidden = true; $('lov-cancel').hidden = !p || !!opts.attach; $('lov-cancel').disabled = false;
    $('lov-arm').textContent = p ? armOf(p.arm).name : '';
    if (lastLaunch) lastLaunch.state = 'asking';
    $('lov-h').textContent = !p ? 'Starting' : opts.attach ? 'Joining ' + p.name : opts.real === true ? 'Connecting ' + p.name : 'Starting ' + p.name;
    $('lov-mode').textContent = !p ? '' : opts.attach ? 'running' : opts.real === true ? 'real hardware' : opts.real === 'camera' ? 'camera only: no arm is driven' : 'simulation'; if (opts.real === true) $('lov-mode').dataset.real = '1'; else delete $('lov-mode').dataset.real;
    $('lov-note').hidden = !opts.note; $('lov-note').textContent = opts.note || '';
    $('prog').hidden = false; delete $('prog').dataset.failed; $('logt').hidden = false; $('logt').textContent = ''; $('prog-bar').style.width = '2%'; $('prog-t').textContent = '';
  }
  function hideProgress() { $('lov').hidden = true; $('prog').hidden = true; $('logt').hidden = true; $('prog-bar').style.width = '0'; behind(false); }
  function behind(off) { Array.prototype.forEach.call(app.children, function (e) { if (!e.classList.contains('scrim')) e.inert = !!off; }); }
  /* Cancel: the launch is stopped for real. Where the page goes then: back to the project that is still running, if
     the cancel came before anything was stopped; otherwise to the projects. A cancelled connection to a real arm
     says what state the arm is in. */
  function cancelLaunch() {
    var L = lastLaunch; if (!L || $('lov-cancel').disabled) return;
    var state = L.state, real = L.opts.real === true; launchRun++; tulip.launching = null; $('lov-cancel').disabled = true; leaving = true;
    $('prog-st').textContent = 'Cancelling'; $('prog-bar').style.width = '0';
    var stop = state === 'launching' ? http('POST', GW + 'active/stop', {}).catch(function () {}).then(function gone(n) {
      n = typeof n === 'number' ? n : 0;
      return wait(500).then(function () { return http('GET', GW + 'active'); }).then(function (now) { if ((now.running || (now.launch && now.launch.phase === 'starting')) && n < 120) return gone(n + 1); });
    }) : Promise.resolve();
    stop.then(function () { return Promise.all([http('GET', GW + 'active'), api.get('active')]); }).catch(function () { return [{}, {}]; }).then(function (r) {
      var st = r[0] || {}, act = r[1] || {}, still = !!(st.running && st.blueprint === tulip.blueprint && state === 'asking'), back = still && PROJECTS.find(function (x) { return x.id === act.id; });
      function go() { leaving = false; if (back) { startLaunch(back, { attach: true }); return; } hideProgress(); if (proj) dropProject(); renderSetup(); $('setup').hidden = false; tab('open'); }
      if (!real) { go(); return; }
      // a real arm: say plainly what happened to it, and wait for the person to have read it
      $('lov-h').textContent = 'Cancelled'; $('prog').hidden = true; $('lov-cancel').hidden = true;
      $('lov-note').hidden = false; $('lov-note').textContent = state === 'launching'
        ? 'The connection to the real arm had been started and was stopped. If its motors were already switched on they are off again: the arm is not held. Nothing is running now.'
        : 'Nothing was connected: the real arm was not touched.' + (back ? ' The simulated project is still running.' : state === 'stopping' ? ' The simulated project had already been stopped.' : '');
      $('launch-again').hidden = false; $('launch-again').textContent = back ? 'Back to the project' : 'Back to projects'; cancelLaunch.then = go;
    });
  }
  function startLaunch(p, opts) {
    var run = ++launchRun, t0 = performance.now(); opts = opts || {}; leaving = false;
    showProgress(p, opts); tulip.launching = p.id;
    $('prog-st').innerHTML = '<span class="spin"></span>'; $('prog-st').appendChild(document.createTextNode(opts.attach ? 'Joining the running project' : 'Asking Desktop to launch ' + p.name));
    var tick = setInterval(function () { if (run !== launchRun) { clearInterval(tick); return; } $('prog-t').textContent = ((performance.now() - t0) / 1000).toFixed(1) + ' s'; }, 100);
    var shown = 0, lastStage = -1, launchPid = null;
    function follow() {
      if (run !== launchRun) return;
      http('GET', GW + 'active').then(function (st) {
        if (run !== launchRun) return;
        var L = st.launch || {}, lines = cleanOutput(L.output);
        lines.slice(shown).forEach(function (l) { if (/\[(inf|war|err)\]|^\$ /.test(l) && !/SHM|zenoh::net/.test(l)) $('logt').appendChild(el('div', '', l.replace(/\[[^\]]*\.py *\] /, ' ').slice(0, 220))); }); shown = lines.length; $('logt').scrollTop = 1e6;
        var text = lines.join('\n'), stage = -1; STAGES.forEach(function (s, i) { if (s[1].test(text)) stage = i; });
        if (stage !== lastStage) {
          lastStage = stage; var label = STAGES[Math.min(STAGES.length - 1, stage + 1)][0];
          $('prog-st').innerHTML = '<span class="spin"></span>'; $('prog-st').appendChild(document.createTextNode(label));
          $('prog-bar').style.width = Math.max(2, Math.round((stage + 1) / STAGES.length * 100)) + '%';
        }
        if (L.error || /^(failed|exited|stopped)$/.test(L.phase || '')) {
          clearInterval(tick);
          if (opts.attach) { resetSetupFooter(); $('setup').hidden = false; tab('open'); return; }   // what was running when the page loaded has ended: show the projects
          var errLine = lines.filter(function (l) { return /Error|\[err\]|error:/i.test(l); }).pop();
          launchFail(run, String(L.error || errLine || ('the blueprint ' + L.phase)).slice(0, 300)); return;
        }
        if (st.running && st.blueprint === tulip.blueprint && (L.phase === 'running' || !L.phase) && (!launchPid || st.pid === launchPid)) {
          clearInterval(tick); $('prog-bar').style.width = '100%';
          findModules().then(function () { if (run === launchRun) { openProject(p); hideProgress(); } }).catch(function (e) { launchFail(run, e.message); });
          return;
        }
        setTimeout(follow, 400);
      }).catch(function (e) { if (run === launchRun) { clearInterval(tick); launchFail(run, 'Desktop did not answer (' + e.message + ')'); } });
    }
    if (opts.attach) { follow(); return; }
    function stopped() {   // one blueprint at a time: stop what runs (another project, or this one with old settings) and wait for it to be gone
      return http('GET', GW + 'active').then(function (st) {
        if (!st.running && !(st.launch && st.launch.phase === 'starting')) return;
        $('prog-st').innerHTML = '<span class="spin"></span>'; $('prog-st').appendChild(document.createTextNode('Stopping what was running'));
        return http('POST', GW + 'active/stop', {}).catch(function () {}).then(function wait1(n) {
          n = typeof n === 'number' ? n : 0;
          return wait(500).then(function () { return http('GET', GW + 'active'); }).then(function (now) { if (now.running && n < 120 && run === launchRun) return wait1(n + 1); });
        });
      });
    }
    // real hardware is asked for in this one request only, after the person held the confirmation (opts.real === true);
    // 'camera' is Camera only: the real camera on DimOS's mock connection, nothing can move, no confirmation
    // a page driven by the app's checks says so (their token): a launch without it is a person's, and the checks keep off it
    var asks = opts.real === true ? { real: true } : opts.real === 'camera' ? { real: 'camera' } : {};
    if (window.__tulipChecks) asks.launched_by = String(window.__tulipChecks);
    api.post('projects/' + p.id + '/activate', asks).then(function (a) {
      if (run !== launchRun) return;
      tulip.realPort = a.real && a.real.can_port || null;
      if (lastLaunch) lastLaunch.state = 'stopping';
      return stopped().then(function () { if (run !== launchRun) return null; if (lastLaunch) lastLaunch.state = 'launching'; return http('POST', '../../apps/@launcher/launch', { blueprint: a.blueprint, config: a.config }); }).then(function (l) { launchPid = l && l.pid; });
    }).then(function () { if (run === launchRun) setTimeout(follow, 300); }).catch(function (e) { clearInterval(tick); launchFail(run, e.message); });
  }
  /* How a project sees: the detector (the ones DimOS's scene module ships, with what each costs). The same field is
     in the New project form ("Advanced") and in Project settings. Changing it restarts the project: DimOS's scene
     registration loads its detector when it starts. The list of things to look for is not here: it belongs to the
     running project (the Perception panel), and changing it restarts nothing. */
  /* The names of the models, as the chat labels who answered (src/tulipulation/answered.py reads them from the models
     that run; test_settings_names.py keeps this table and that code in step). A detector runs with a segmenter that
     outlines what it found: DimOS's "yolo" masks are its YOLO-E box segmenter, and the YOLO-E detector makes its own
     masks. On real hardware a project on DimOS's default runs DimOS's real-hardware default. */
  var MODEL = { owlv2: 'OWLv2', moondream: 'Moondream', yoloe: 'YOLOE', yolo: 'YOLOE', edgetam: 'EdgeTAM' };
  var RUNS = { owlv2: ['owlv2', 'yolo'], moondream: ['moondream', 'yolo'], yoloe: ['yoloe', 'none'] }, REAL_DEFAULT = ['moondream', 'edgetam'];
  function findsWith(detector, real) {
    var d = DETECTORS.filter(function (x) { return x.id === detector; })[0], pair = real && d && d.default ? REAL_DEFAULT : RUNS[detector] || [detector, 'none'];
    return MODEL[pair[0]] + (pair[1] === 'none' || (pair[0] === 'yoloe' && pair[1] === 'yolo') ? '' : ' + ' + MODEL[pair[1]]);
  }
  /* The free description of the picture: the local model (DimOS's Moondream, or the project's own when it is the
     detector), DimOS's VLM agent model through the project's OpenAI key as the fallback. */
  var DESCRIBERS_SAY = { local: 'Moondream', openai: 'gpt-4o' };
  function describesWith(how) {
    return how === 'local' ? DESCRIBERS_SAY.local + ' (local), nothing else' : how === 'openai' ? DESCRIBERS_SAY.openai + ' (through the project\'s OpenAI key)' : DESCRIBERS_SAY.local + ' (local), ' + DESCRIBERS_SAY.openai + ' if it is not available';
  }
  /* A project's two looking jobs, named as the chat names them: what describes the picture in free words, and what finds
     the things on the list. `real`: the project runs on real hardware or in Camera only. */
  function seeingForm(host, value, changed, real) {
    var cur = { detector: value.detector, describe_with: value.describe_with || 'auto' };
    host.textContent = '';
    var f0 = el('div', 'fl job'), lab0 = el('span', 'lab'); lab0.appendChild(el('span', '', 'Describes with')); lab0.appendChild(el('span', '', 'what the camera shows, in free words')); f0.appendChild(lab0);
    var pick = el('select', 'jobsel'); pick.id = host.id + '-desc'; pick.setAttribute('aria-label', 'Describes with');
    ['auto', 'local', 'openai'].forEach(function (how) { var o = el('option', '', describesWith(how)); o.value = how; pick.appendChild(o); });
    pick.value = cur.describe_with; pick.addEventListener('change', function () { cur.describe_with = pick.value; changed(); }); f0.appendChild(pick);
    var f1 = el('div', 'fl job'), lab1 = el('span', 'lab'); lab1.appendChild(el('span', '', 'Finds with')); lab1.appendChild(el('span', '', 'the things on the list, in the camera picture')); f1.appendChild(lab1);
    var list = el('div', 'dtcs'); list.setAttribute('role', 'radiogroup'); list.setAttribute('aria-label', 'Finds with'); f1.appendChild(list);
    DETECTORS.forEach(function (d) {
      var b = el('button', 'dtc'); b.type = 'button'; b.setAttribute('role', 'radio'); b.dataset.detector = d.id;
      b.appendChild(el('span', 'dot')); var n = el('span', 'n', findsWith(d.id, real)); if (d.default) n.appendChild(el('small', '', real ? 'DimOS default on real hardware' : 'DimOS default')); b.appendChild(n);
      // on real hardware the default is DimOS's real-hardware setting: the words and figures measured for the simulated one do not apply
      var realDefault = real && d.default;
      b.appendChild(el('span', 'w', realDefault ? 'DimOS\'s own setting for real hardware (its real-arm blueprints use it). Finds things by their names, then outlines them.' : d.what)); b.appendChild(el('span', 'c', realDefault ? 'Not measured on this bench' : d.cost));
      b.addEventListener('click', function () { cur.detector = d.id; mark(); changed(); });
      list.appendChild(b);
    });
    f1.appendChild(el('p', 'jobwhy', 'The model loads when the project starts, so changing it restarts the project.'));
    function mark() { Array.prototype.forEach.call(list.children, function (b) { b.setAttribute('aria-checked', String(b.dataset.detector === cur.detector)); }); }
    host.appendChild(f0); host.appendChild(f1); mark();
    return { value: function () { return { detector: cur.detector, describe_with: cur.describe_with }; } };
  }
  /* What the running project looks for. No list is written in the page or the server: in simulation it is the words of
     the things on the simulated bench (asked of the run: the simulator module's scene_things), less what the user took
     out, plus what the user added, in the user's order; on real hardware and in Camera only it is only what the user
     said is on the bench, empty at first. src/tulipulation/seeing.py makes the same list for the blueprint. */
  var sceneThings = null;   // {things, words} of the running simulated bench; null until the run has answered
  function tidyWords(list) { var out = []; (list || []).forEach(function (w) { w = String(w).replace(/\s+/g, ' ').trim().slice(0, 40); if (w && out.map(function (x) { return x.toLowerCase(); }).indexOf(w.toLowerCase()) < 0) out.push(w); }); return out.slice(0, 12); }
  function lookFor() {
    if (!proj) return [];
    var per = proj.perception || {}, lf = per.look_for || {};
    if (tulip.real) return tidyWords(lf.real);
    var scene = tidyWords(sceneThings ? sceneThings.words : []), low = function (w) { return w.toLowerCase(); };
    var sim = lf.sim;
    if (!sim && Array.isArray(per.prompts)) { var whole = tidyWords(per.prompts); sim = { added: whole.filter(function (w) { return scene.map(low).indexOf(low(w)) < 0; }), removed: scene.filter(function (w) { return whole.map(low).indexOf(low(w)) < 0; }), order: whole }; }
    sim = sim || {};
    var gone = tidyWords(sim.removed).map(low), list = tidyWords(scene.filter(function (w) { return gone.indexOf(low(w)) < 0; }).concat(tidyWords(sim.added)));
    var order = tidyWords(sim.order).map(low);
    if (order.length) list.sort(function (a, b) { var ia = order.indexOf(low(a)), ib = order.indexOf(low(b)); return (ia < 0 ? 1e3 : ia) - (ib < 0 ? 1e3 : ib); });
    return list;
  }
  /* The user's list, stored as what it changes (simulation) or as it is (real), and told to the run: the chat module
     gives it to the agent with the next message. Nothing restarts. */
  function setLookFor(words) {
    if (!proj) return Promise.resolve([]);
    words = tidyWords(words);
    var low = function (w) { return w.toLowerCase(); }, scene = tidyWords(sceneThings ? sceneThings.words : []), change;
    if (tulip.real) change = { real: words };
    else change = { sim: { added: words.filter(function (w) { return scene.map(low).indexOf(low(w)) < 0; }), removed: scene.filter(function (w) { return words.map(low).indexOf(low(w)) < 0; }), order: words } };
    proj.perception.look_for = Object.assign({}, proj.perception.look_for || {}, change); delete proj.perception.prompts;
    if (proj.whole && proj.whole.perception) { proj.whole.perception.look_for = proj.perception.look_for; delete proj.whole.perception.prompts; }
    var told = mods.agent ? rpc('agent', 'set_look_for', [words]).catch(function () {}) : Promise.resolve();
    (tulip.onLookFor || []).forEach(function (f) { f(words); });
    return Promise.all([saveProject({ perception: { look_for: change } }), told]).then(function () { return words; });
  }
  function loadScene() {   // what is on the simulated bench now (nothing to ask on real hardware)
    sceneThings = null;
    if (tulip.real || !mods.sim) { (tulip.onLookFor || []).forEach(function (f) { f(lookFor()); }); return Promise.resolve(); }
    return rpc('sim', 'scene_things').then(function (r) { sceneThings = r || { things: {}, words: [] }; }).catch(function () { sceneThings = { things: {}, words: [] }; }).then(function () { (tulip.onLookFor || []).forEach(function (f) { f(lookFor()); }); });
  }
  function sameSeeing(a, b) { return a.detector === b.detector && (a.describe_with || 'auto') === (b.describe_with || 'auto'); }
  function defaultSeeing() { var d = DETECTORS.filter(function (x) { return x.default; })[0] || DETECTORS[0] || { id: '' }; return { detector: d.id }; }
  var npSeeing = null;
  // the form's detector: a plain field (the project's settings show what was measured for each of them)
  function newSeeing() {
    var sel = $('np-det'); sel.textContent = '';
    DETECTORS.forEach(function (d) { var o = el('option', '', findsWith(d.id, false) + (d.default ? ' (DimOS default)' : '')); o.value = d.id; o.title = d.what + ' ' + d.cost; sel.appendChild(o); });
    sel.value = defaultSeeing().detector;
    npSeeing = { value: function () { return { detector: sel.value || defaultSeeing().detector }; } };
  }
  var psetForm = null;
  function openSettings() {
    if (!proj) return; var was = { detector: proj.perception.detector, describe_with: proj.perception.describe_with || 'auto' };
    $('pset-note').textContent = '';
    // the agent reads both when the project starts: either change restarts it
    psetForm = seeingForm($('pset-seeing'), was, function () {
      var now = psetForm.value(), same = sameSeeing(now, was); $('pset-yes').disabled = same;
      var d = DETECTORS.filter(function (x) { return x.id === now.detector; })[0];
      $('pset-note').textContent = same ? '' : now.detector !== was.detector && d && /Watch/.test(d.cost) && proj.watch ? 'Watch is on in this project: the two do not fit on 8 GB.' : 'The project restarts to take this.';
    }, !!tulip.real);
    $('pset-yes').disabled = true; psetForm.was = was; $('pset').hidden = false;
  }
  $('pset-no').addEventListener('click', function () { $('pset').hidden = true; }); $('pset-x').addEventListener('click', function () { $('pset').hidden = true; });
  $('pset-yes').addEventListener('click', function () {
    var now = psetForm.value(); $('pset').hidden = true;
    saveProject({ perception: now }).then(function (p) { if (p && p.perception) proj.perception = p.perception; else { proj.perception.detector = now.detector; proj.perception.describe_with = now.describe_with; } tulip.relaunch(); });
  });

  $('launch').addEventListener('click', function () {
    var body = { name: $('pname').value.trim() || $('pname').placeholder, task: $('goal').value.trim() || $('goal').placeholder, arm: draft.arm, cameras: draft.cams.map(function (t) { return { type: t }; }), api_key: $('pkey').value.trim() };
    if (npSeeing && !sameSeeing(npSeeing.value(), defaultSeeing())) body.perception = npSeeing.value();
    $('pkey').value = ''; $('launch').disabled = true;
    api.post('projects', body).then(function (p) { $('launch').disabled = false; PROJECTS.unshift(p); newSeeing(); openChoice(p); }).catch(function (e) { $('launch').disabled = false; showProgress(); launchFail(++launchRun, e.message); });
  });
  // the overlay's ways on after a failure
  $('launch-again').addEventListener('click', function () { var then = cancelLaunch.then; cancelLaunch.then = null; if (then) { then(); return; } resetSetupFooter(); if (proj) dropProject(); renderSetup(); $('setup').hidden = false; tab('open'); });
  $('lov-cancel').addEventListener('click', cancelLaunch);
  $('lov-again').addEventListener('click', function () { if (lastLaunch && lastLaunch.opts.real !== true) startLaunch(lastLaunch.p, lastLaunch.opts.attach ? {} : lastLaunch.opts); });
  $('lov-sim').addEventListener('click', function () { if (lastLaunch) startLaunch(lastLaunch.p, {}); });
  function resetSetupFooter() { launchRun++; tulip.launching = null; hideProgress(); $('launch-again').hidden = true; $('bpn').hidden = false; tab($('tab-open').getAttribute('aria-selected') === 'true' ? 'open' : 'new'); }

  /* Opening a project: one project, two modes. When its arm is plugged in (and this version can run it), the
     project asks where to run, the mode it last ran in first. Real hardware then asks for the held confirmation
     and connects directly. Otherwise it opens simulated, and the overlay says why real is not offered. */
  function realNames() { return ARMS.filter(function (a) { return a.real; }).map(function (a) { return a.name; }).join(' and the '); }
  function realFor(p) { var a = armOf(p.arm); return !a.real ? 'This version runs only the ' + realNames() + ' on real hardware.' : a.found ? '' : 'Real hardware is not offered: no ' + a.name + ' is plugged in.'; }
  /* Camera only: the project's real camera with no arm driven (DimOS's mock connection stands in for the arm).
     Offered when the project's wrist camera is plugged in, whether or not the arm is. Nothing can move, so it
     starts without the held confirmation. */
  function camFor(p) { var c = (p.cameras || [])[0], m = c && (c.mount || defMount(0, p.arm)); return !!armOf(p.arm).real && !!c && (c.type === 'oak' || c.type === 'uvc') && m.parent === 'gripper' && !!camOf(c.type).found; }
  function openChoice(p) {
    var why = realFor(p), cam = camFor(p);
    if (why && !cam) { startLaunch(p, { note: armOf(p.arm).real ? why : '' }); return; }
    var a = armOf(p.arm), last = p.last_mode === 'real' && !why ? 'real' : p.last_mode === 'camera' && cam ? 'cam' : 'sim';
    $('modeask-h').textContent = 'Open ' + p.name; $('mode-real-say').textContent = 'The ' + a.name + ' on your desk (' + (a.found_how || 'detected') + '). It asks once more before it connects.';
    $('mode-cam-say').textContent = 'The real ' + camOf(((p.cameras || [])[0] || {}).type || 'oak').name + ' on your desk. No arm is driven: the drawn arm is a stand-in and nothing can move.';
    $('mode-real').hidden = !!why; $('mode-cam').hidden = !cam;
    $('modeask-note').hidden = !why; $('modeask-note').textContent = why;
    ['sim', 'real', 'cam'].forEach(function (m) { $('mode-' + m).classList.toggle('first', last === m); });
    var box = $('mode-sim').parentNode; box.classList.toggle('three', !why && cam);
    ['cam', 'real', 'sim'].forEach(function (m) { box.insertBefore($('mode-' + m), box.firstChild); }); box.insertBefore($('mode-' + last), box.firstChild);
    openChoice.p = p; $('setup').hidden = true; $('modeask').hidden = false; $('mode-' + last).focus();
  }
  $('mode-cam').addEventListener('click', function () { $('modeask').hidden = true; startLaunch(openChoice.p, { real: 'camera' }); });
  $('mode-sim').addEventListener('click', function () { $('modeask').hidden = true; startLaunch(openChoice.p, {}); });
  $('mode-real').addEventListener('click', function () { $('modeask').hidden = true; askReal(openChoice.p); });
  $('modeask-x').addEventListener('click', function () { $('modeask').hidden = true; if (!launched) { $('setup').hidden = false; tab('open'); } });
  function openProject(p) {
    // On real hardware (told by the running modules) this step shows the arm only: no simulated cameras, table or
    // objects. The project itself is the same one: `whole` is it as stored.
    var mode = realMode(), whole = p.whole || p; tulip.real = mode; app.dataset.mode = mode ? 'real' : 'sim';
    tulip.cameraOnly = mode === 'mock' && !!mods.oak; $('tele-note').hidden = !tulip.cameraOnly;
    // of its cameras, a real run has the wrist camera when its driver is in the run (the OAK)
    p = mode ? Object.assign({}, whole, { cameras: mods.oak ? whole.cameras.slice(0, 1) : [], whole: whole }) : whole;
    proj = p; tasks = p.tasks; cur = Math.min(p.task || 0, tasks.length - 1);
    p.cameras.forEach(function (c, i) { c.mount = c.mount || defMount(i, p.arm); }); p.poses = p.poses || []; if (!p.perception) p.perception = defaultSeeing();
    var a = armOf(p.arm);
    $('setup-name').textContent = p.name;
    var can = !!a.real;   // the arms this version runs on real hardware (DimOS's stock connection for each: server/api.py REAL_ARMS)
    // "plugged in", not "connected": in simulation and in Camera only the real arm is not used, whatever is on the USB port
    $('band-hw-txt').textContent = a.found ? a.name + ' plugged in' : 'No real ' + a.name + ' plugged in'; $('band-hw').title = a.found ? (tulip.real === 'real' ? 'This project is driving the real arm.' : 'The real arm is plugged into this computer. It is not used in this mode.') : 'The real arm is not plugged into this computer.'; $('band-hw').classList.toggle('none', !a.found);
    for (var i = 0; i < 4; i++) { var on = i < p.cameras.length; removePanel('cam' + i); if (on) { camHead(i, camOf(p.cameras[i].type).name, mode ? 'real' : 'simulated'); P['cam' + i].dataset.title = camTitle(i); } }
    removePanel('motors');
    // the cameras: the first above Perception and any others under it (the default, so Perception stays next to the wrist
    // camera); without Perception in a column, at the top of the first column
    p.cameras.forEach(function (c, i) {
      var id = 'cam' + i, perc = find('perception');
      if (perc && perc.parent.d === 'col') perc.parent.kids.splice(perc.i + i, 0, leaf(id, 0.8));
      else { var col = firstCol(layout); if (col) col.kids.splice(i, 0, leaf(id, 0.8)); else insertEdge(id, 'left'); }
    });
    // the Motors panel: only on real hardware, when the run listens to the arm's motors (the real OpenYAM), under the 3D
    // view, minimised: its header says the worst and shows the warm circle
    if (motorsShown()) {
      var v = find('view');
      if (v && v.parent.d === 'col') v.parent.kids.splice(v.i + 1, 0, leaf('motors', 0.62, { min: true }));
      else if (v) insertAt('view', 'motors', 'bottom', { min: true }); else addPanel('motors', { min: true });
    }
    tidy(layout);
    maxId = null; renderDock();
    launched = true; tulip.launching = null; $('setup').hidden = true; resetSetupFooter(); renderTask(); band();
    goLive(p);
  }
  function leaveProject() {
    if (recording && mods.episodes) rpc('episodes', 'command', ['discard']).catch(function () {});
    launched = false; stopLive(); var was = proj; proj = null; tulip.ready = false; recording = null; replay = null; delete app.dataset.rec; delete app.dataset.replay;
    smooth.reset('No project is running.');
    leaving = true;   // this page stopped it: do not join it again while it winds down
    $('setup').hidden = false; tab('open');
    return http('POST', GW + 'active/stop', {}).catch(function () {}).then(function () { return was; });
  }
  /* Real hardware: one confirmation that says what will happen, held for a second and a half. */
  (function () {
    var t0 = 0, raf = 0;
    function reset() { cancelAnimationFrame(raf); t0 = 0; $('hold-fill').style.width = '0'; }
    function step() { var f = Math.min(1, (performance.now() - t0) / 1500); $('hold-fill').style.width = (f * 100) + '%'; if (f >= 1) { reset(); $('sheet').hidden = true; goReal(); return; } raf = requestAnimationFrame(step); }
    var asked = null;
    askReal = function (p) { asked = p; reset(); $('stay').textContent = !launched ? 'Not now' : tulip.real === 'real' ? 'Keep it running' : 'Stay in simulation'; $('sheet').hidden = false; $('stay').focus(); };
    $('hold').addEventListener('pointerdown', function (e) { e.preventDefault(); t0 = performance.now(); raf = requestAnimationFrame(step); });
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (n) { $('hold').addEventListener(n, reset); });
    $('stay').addEventListener('click', function () { reset(); $('sheet').hidden = true; if (!launched && !proj) { $('setup').hidden = false; tab('open'); } });
    // connects directly: the simulated project, if one is up, is stopped by the launch itself; the workbench stays behind the overlay
    function goReal() { var p = asked || (proj && (proj.whole || proj)); if (!p) return; if (launched) { launched = false; stopLive(); tulip.ready = false; smooth.reset('Connecting to the real ' + armOf(p.arm).name + '…'); } startLaunch(p, { real: true }); }
    // Restart: the open project again, in the mode it runs in. On the real arm the same warning as going back (the
    // motors switch off and the arm drops) and then the held confirmation, as when it is opened on real hardware.
    $('restart').addEventListener('click', function () {
      if (!proj) return;
      var p = proj.whole || proj, lost = recording ? ' The episode you are recording now is discarded.' : '';
      $('leave-h').textContent = 'Restart ' + p.name + '?';
      $('leave-say').textContent = tulip.real === 'real'
        ? 'The real arm is connected. Restarting stops it first: DimOS switches the motors off and the arm DROPS from where it is (it has no brakes). Bring it to rest first: Home folds it. Then you confirm the real arm again.' + lost
        : 'The project stops and starts again in the same mode.' + lost;
      $('leave-yes').textContent = 'Restart'; $('leave').dataset.then = 'restart'; $('leave').hidden = false; $('leave-no').focus();
    });
  })();
  function closeProject() {
    if (!proj) return;
    $('leave-h').textContent = 'Leave ' + proj.name + '?';
    // the owner's words (2026-11-23); an episode being recorded is still said, because closing throws it away
    $('leave-say').textContent = 'By closing the project you are ending the blueprint. Make sure the arm is in its resting position.' + (recording ? ' The episode you are recording now is discarded.' : '');
    $('leave').hidden = false; $('leave-no').focus();
  }
  $('leave-no').addEventListener('click', function () { $('leave').hidden = true; delete $('leave').dataset.then; $('leave-yes').textContent = 'Leave project'; });
  $('leave-yes').addEventListener('click', function () {
    $('leave').hidden = true; var then = $('leave').dataset.then; delete $('leave').dataset.then; $('leave-yes').textContent = 'Leave project';
    if (then === 'stop-run') { var was = homeRun; if (was && was.foreign) present(); leaving = true; hideRun(); http('POST', GW + 'active/stop', {}).catch(function () {}).then(function () { if (was) notify('Tulipulation', was.p.name + ' was stopped.', 'info'); }); return; }
    if (then === 'open-other') { var next = openOther.p; if (homeRun && homeRun.foreign) present(); hideRun(); openChoice(next); return; }
    if (then === 'restart' && proj) {
      var rp = proj.whole || proj;
      if (tulip.real === 'real') { askReal(rp); return; }   // the held confirmation, as when it is opened on real hardware
      launched = false; stopLive(); tulip.ready = false; smooth.reset('Restarting ' + rp.name + '…');
      startLaunch(rp, tulip.cameraOnly ? { real: 'camera' } : tulip.real === 'mock' ? { real: 'mock' } : {});
      return;
    }
    if (then === 'sim') { var p = proj.whole || proj; launched = false; stopLive(); tulip.ready = false; smooth.reset('Starting ' + p.name + '…'); tulip.real = ''; tulip.cameraOnly = false; startLaunch(p); return; }
    leaveProject();
  });
  $('setup-x').addEventListener('click', function () { resetSetupFooter(); $('setup').hidden = true; });

  /* ───────── dock: panels you can move, resize, maximise and close ───────── */
  for (var ci = 3; ci >= 0; ci--) {
    var sct = el('section', 'panel'); sct.dataset.id = 'cam' + ci; sct.dataset.title = MOUNTS[ci] + ' camera';
    sct.innerHTML = '<div class="ph"><span class="t" id="camt' + ci + '">' + MOUNTS[ci] + ' camera</span><span class="s" id="camsub' + ci + '"></span><span class="sp"></span><button class="btn quiet mnt" data-cam="' + ci + '" style="height:22px;font-size:12px">Mount</button></div><div class="viewbox" id="cambox' + ci + '"><canvas id="camcv' + ci + '"></canvas><span class="tagc" id="camtag' + ci + '" hidden>REPLAY</span><button class="btn calb" id="calb' + ci + '" data-cam="' + ci + '">Calibrate</button><div class="loading" id="camload' + ci + '">Waiting for the camera…</div>' + (ci === 0 ? '<button class="ovl" id="det-toggle" aria-pressed="false">Detections</button>' : '') + '</div>';
    $('stash').insertBefore(sct, $('stash').firstChild);
  }
  var P = {}; document.querySelectorAll('#stash .panel').forEach(function (p) { P[p.dataset.id] = p; });
  // Perception sits under the wrist camera (the first camera goes above it when a project opens): what is found next to
  // the picture it is found in (the owner's choice, 2026-11-27); the right column is the agent's and the poses'
  // The dock is a tree of splits: panels side by side in a 'row', stacked in a 'col', at any depth, so a panel can span
  // under or beside several others (the owner's ask, 2026-11-30: the wrist camera beside the 3D view, the recordings
  // across both below). A split {d, kids, f, w}; a panel {id, f, min}. `f`: a share of its split's free length;
  // `w`: a fixed width in px, in a row (a side column); `min`: the panel shows its header only.
  function split(d, kids, extra) { return Object.assign({ d: d, kids: kids, f: 1 }, extra || {}); }
  function leaf(id, f, extra) { return Object.assign({ id: id, f: f == null ? 1 : f }, extra || {}); }
  var layout = split('row', [
    split('col', [leaf('perception', 0.85), leaf('teleop', 1)], { w: 300 }),
    split('col', [leaf('view', 0.66), leaf('recs', 0.34)]),
    split('col', [leaf('agent', 0.80), leaf('poses', 0.20)], { w: 330 })   // the chat needs the height: its messages, the line under them, the chips and the field
  ]);
  var maxId = null;
  Object.keys(P).forEach(function (id) {
    var ph = P[id].querySelector('.ph');
    var mn = el('button', 'ib'); mn.innerHTML = ICON.min; mn.dataset.act = 'min'; mn.setAttribute('aria-label', 'Minimise ' + P[id].dataset.title); mn.title = 'Minimise'; mn.addEventListener('click', function (e) { e.stopPropagation(); var at = find(id); if (!at) return; var it = at.node; if (maxId) { maxId = null; it.min = true; } else it.min = !it.min; renderDock(); mn.focus(); });
    ph.appendChild(mn);
    var mx = el('button', 'ib'); mx.innerHTML = ICON.max; mx.dataset.act = 'max'; mx.setAttribute('aria-label', 'Maximise ' + P[id].dataset.title); mx.title = 'Maximise'; mx.addEventListener('click', function (e) { e.stopPropagation(); maxId = maxId === id ? null : id; renderDock(); mx.focus(); });
    var cl = el('button', 'ib'); cl.innerHTML = ICON.x; cl.dataset.act = 'close'; cl.setAttribute('aria-label', 'Close ' + P[id].dataset.title); cl.title = 'Close (the Panels menu opens it again)'; cl.addEventListener('click', function () { removePanel(id); maxId = null; renderDock(); });
    ph.appendChild(mx); ph.appendChild(cl);
    P[id]._min = mn; P[id]._max = mx;
    ph.addEventListener('pointerdown', function (e) { if (e.target.closest('button,select,input')) return; startDrag(id, e); });
    // a minimised panel is only its header: pressing the header opens it again
    ph.addEventListener('click', function (e) { if (e.target.closest('button,select,input') || P[id].classList.contains('dragging') || P[id]._justDragged) return; var at = find(id); if (at && at.node.min && !maxId) { at.node.min = false; renderDock(); } });
  });
  /* The two buttons say what they will do now: a minimised panel offers to open it again (not to minimise it), a
     maximised one to put it back. Icon, tooltip and name for screen readers change together. */
  function headButtons() {
    Object.keys(P).forEach(function (id) {
      var at = find(id), it = at && at.node, isMin = !!(it && it.min && !maxId), isMax = maxId === id, t = P[id].dataset.title;
      var mn = P[id]._min, mx = P[id]._max;
      mn.innerHTML = isMin ? ICON.open : ICON.min; mn.title = isMin ? 'Restore' : 'Minimise'; mn.setAttribute('aria-label', (isMin ? 'Restore ' : 'Minimise ') + t); mn.dataset.state = isMin ? 'min' : '';
      mn.setAttribute('aria-expanded', String(!isMin));
      mx.innerHTML = isMax ? ICON.unmax : ICON.max; mx.title = isMax ? 'Restore' : 'Maximise'; mx.setAttribute('aria-label', (isMax ? 'Restore ' : 'Maximise ') + t); mx.dataset.state = isMax ? 'max' : '';
      mx.hidden = isMin;   // a minimised panel is opened first
      var ph = P[id].querySelector('.ph'); ph.title = isMin ? 'Restore ' + t : (ph.dataset.own || '');   // back to the header's own words (a camera's name and where its pose comes from)
    });
  }
  /* a camera's mount: where it sits on the gripper or on the table. The simulated camera is placed from these six
     numbers when the blueprint starts, so applying a change restarts the project. */
  function mountMenu(i, anchor) {
    if (!proj || !proj.cameras[i]) return; var m = Object.assign({}, proj.cameras[i].mount), grip = m.parent === 'gripper', dirty = false;
    openMenu(anchor, function (pop) {
      pop.classList.add('pop'); pop.dataset.mount = i; pop.appendChild(el('span', 'hd', camOf(proj.cameras[i].type).name + ' mount'));
      function row(label, node) { var r = el('label', 'mrow'); r.appendChild(el('span', 'muted', label)); r.appendChild(node); pop.appendChild(r); }
      var sel = document.createElement('select'); sel.dataset.field = 'parent'; [['gripper', 'Gripper'], ['table', 'Table (fixed)']].forEach(function (o) { var op = document.createElement('option'); op.value = o[0]; op.textContent = o[1]; sel.appendChild(op); });
      sel.value = m.parent; sel.addEventListener('change', function () { proj.cameras[i].draft = sel.value === 'gripper' ? defMount(0) : defMount(i || 1); closeMenu(); mountMenu2(i, anchor, proj.cameras[i].draft); });
      row('Attached to', sel);
      [['fwd', grip ? 'Ahead of the fingertips, cm' : 'In front of the base, cm', 0.5], ['left', 'To the left, cm', 0.5], ['up', grip ? 'Above the gripper, cm' : 'Above the table, cm', 0.5], ['tilt', 'Tilt down, °', 1], ['pan', 'Pan left, °', 1], ['roll', 'Roll, °', 1]].forEach(function (f) {
        var n = document.createElement('input'); n.type = 'number'; n.step = f[2]; n.value = m[f[0]]; n.dataset.field = f[0]; n.addEventListener('input', function () { var v = parseFloat(n.value); if (isFinite(v)) { m[f[0]] = v; dirty = true; ap.disabled = false; } }); row(f[1], n);
      });
      var ap = el('button', 'btn pri', 'Apply and restart'); ap.type = 'button'; ap.dataset.act = 'apply'; ap.disabled = !mountMenu.pending; ap.style.justifyContent = 'center';
      ap.addEventListener('click', function () { closeMenu(); mountMenu.pending = false; proj.cameras[i].mount = m; delete proj.cameras[i].draft; delete proj.cameras[i].calibration; delete proj.cameras[i].calibration_real;   // a moved camera is not calibrated any more
        saveProject({ cameras: (proj.whole || proj).cameras.map(function (c) { return { type: c.type, mount: c.mount, calibration: c.calibration || null, calibration_real: c.calibration_real || null }; }) }).then(function () { tulip.relaunch(); }); });
      pop.appendChild(ap);
      var rs = el('button', '', 'Reset to the default'); rs.type = 'button'; rs.addEventListener('click', function () { closeMenu(); mountMenu2(i, anchor, defMount(grip ? 0 : (i || 1))); }); pop.appendChild(rs);
      pop.appendChild(el('span', 'muted', 'Changing a mount restarts the project.'));
    });
  }
  function mountMenu2(i, anchor, mount) { var keep = proj.cameras[i].mount; proj.cameras[i].mount = mount; mountMenu.pending = true; mountMenu(i, anchor); proj.cameras[i].mount = keep; }
  document.querySelectorAll('.mnt').forEach(function (b) { b.addEventListener('click', function () { mountMenu.pending = false; mountMenu(+b.dataset.cam, b); }); });
  /** The Motors panel has something to show: a real run that listens to its arm's motors (generator.build_real). */
  function motorsShown() { return tulip.real === 'real' && !!mods.motorHealth; }
  /** Where a panel is in the tree: {node, parent, i}, or null. */
  function find(id, node) {
    node = node || layout;
    for (var i = 0; i < node.kids.length; i++) {
      var k = node.kids[i];
      if (k.id === id) return { node: k, parent: node, i: i };
      if (k.kids) { var got = find(id, k); if (got) return got; }
    }
    return null;
  }
  function firstCol(node) { if (node.d === 'col') return node; for (var i = 0; i < node.kids.length; i++) if (node.kids[i].kids) { var c = firstCol(node.kids[i]); if (c) return c; } return null; }
  /** Shares that add up to 1 among the parts without a fixed width; a row always keeps one part that fills. */
  function normalize(node) {
    var row = node.d === 'row';
    if (row && node.kids.length && node.kids.every(function (k) { return k.w != null; })) delete node.kids.reduce(function (a, b) { return a.w > b.w ? a : b; }).w;
    var flex = node.kids.filter(function (k) { return !(row && k.w != null); }), sum = flex.reduce(function (t, k) { return t + (k.f || 0); }, 0);
    flex.forEach(function (k) { k.f = sum > 0 ? (k.f || 0) / sum : 1 / flex.length; });
  }
  /** After a change: an empty split goes, one with a single part gives it its place, a split inside one of the same
      direction joins it, fixed widths stay only in rows; the root stays a split. */
  function tidy(node) {
    node.kids.forEach(function (k) { if (k.kids) tidy(k); });
    for (var i = node.kids.length - 1; i >= 0; i--) {
      var k = node.kids[i];
      if (!k.kids) continue;
      if (!k.kids.length) { node.kids.splice(i, 1); continue; }
      if (k.kids.length === 1) { var only = k.kids[0]; only.f = k.f; if (k.w != null) only.w = k.w; else delete only.w; node.kids[i] = only; continue; }
      if (k.d === node.d) {
        var share = k.f, total = k.kids.reduce(function (t, x) { return t + (x.f || 0); }, 0) || 1;
        node.kids.splice.apply(node.kids, [i, 1].concat(k.kids.map(function (x) { x.f = share * (x.f || 0) / total; return x; })));
      }
    }
    if (node.d !== 'row') node.kids.forEach(function (k) { delete k.w; });
    normalize(node);
    if (node === layout && node.kids.length === 1 && node.kids[0].kids) layout = split(node.kids[0].d, node.kids[0].kids);
  }
  function removePanel(id) { var at = find(id); if (!at) return; at.parent.kids.splice(at.i, 1); tidy(layout); }
  /** Panel `id` beside panel `target` (zone left, right, top or bottom): it takes half of the target's place. */
  function insertAt(target, id, zone, extra) {
    var at = find(target); if (!at) { addPanel(id, extra); return; }
    var d = zone === 'left' || zone === 'right' ? 'row' : 'col', after = zone === 'right' || zone === 'bottom', nw = leaf(id, 1, extra), t = at.node;
    if (at.parent.d === d) {
      nw.f = t.f / 2; t.f = t.f / 2;
      if (t.w != null) { nw.w = Math.max(200, Math.round(t.w / 2)); t.w = Math.max(200, t.w - nw.w); }
      at.parent.kids.splice(at.i + (after ? 1 : 0), 0, nw);
    } else {
      var sp = split(d, after ? [t, nw] : [nw, t], { f: t.f });
      if (t.w != null) { sp.w = t.w; delete t.w; }
      t.f = 0.5; nw.f = 0.5; at.parent.kids[at.i] = sp;
    }
    tidy(layout);
  }
  /** Panel `id` along a whole edge of the dock: across its full width (top, bottom) or height (left, right). */
  function insertEdge(id, edge, extra) {
    var d = edge === 'left' || edge === 'right' ? 'row' : 'col', after = edge === 'right' || edge === 'bottom', nw = leaf(id, 1, extra);
    if (d === 'row') nw.w = 320; else nw.f = 0.3;
    if (layout.d === d) {
      if (d === 'col') layout.kids.forEach(function (k) { k.f = (k.f || 0) * 0.7; });
      layout.kids.splice(after ? layout.kids.length : 0, 0, nw);
    } else {
      var old = layout; old.f = 0.7; delete old.w;
      layout = split(d, after ? [old, nw] : [nw, old]);
    }
    tidy(layout);
  }
  /** A panel opened from the Panels menu: at the foot of the dock's last column. */
  function addPanel(id, extra) {
    var nw = leaf(id, 0.5, extra);
    if (!layout.kids.length) layout.kids.push(nw);
    else if (layout.d === 'row') {
      var last = layout.kids[layout.kids.length - 1];
      if (last.kids && last.d === 'col') last.kids.push(nw);
      else { var sp = split('col', [last, nw], { f: last.f }); if (last.w != null) { sp.w = last.w; delete last.w; } last.f = 1; layout.kids[layout.kids.length - 1] = sp; }
    } else { nw.f = 0.3; layout.kids.push(nw); }
    tidy(layout);
  }
  function minLeaf(k) { return !k.kids && !!k.min; }
  function renderDock() {
    var dock = $('dock'); Object.keys(P).forEach(function (id) { $('stash').appendChild(P[id]); }); dock.innerHTML = '';
    if (maxId) { dock.dataset.dir = 'row'; P[maxId].classList.remove('min'); P[maxId].style.flex = '1 1 0'; P[maxId].style.alignSelf = ''; dock.appendChild(P[maxId]); }
    else { dock.dataset.dir = layout.d; fill(layout, dock); }
    headButtons();
    if (world3) world3.resize();
  }
  /** A split's parts into a box, with a separator between each two: 5 px to drag (.vs between parts side by side, .hs
      between stacked ones), a fixed one beside a minimised panel. */
  function fill(node, box) {
    var row = node.d === 'row';
    var open = node.kids.reduce(function (t, k) { return t + ((row && k.w != null) || (!row && minLeaf(k)) ? 0 : k.f); }, 0) || 1;
    node.kids.forEach(function (k, i) {
      if (i) {
        var fixed = !row && (minLeaf(k) || minLeaf(node.kids[i - 1])), sep = el('div', (row ? 'vs' : 'hs') + (fixed ? ' fixed' : ''));
        box.appendChild(sep); if (!fixed) splitter(sep, node, i);
      }
      var n = k.kids ? el('div', 'dsplit ' + (k.d === 'col' ? 'dcol' : 'drow')) : P[k.id];
      if (k.kids) fill(k, n);
      else { n.classList.toggle('min', !!k.min); n.style.alignSelf = k.min && row ? 'flex-start' : ''; }
      n.style.flex = row && k.w != null ? '0 0 ' + k.w + 'px' : !row && minLeaf(k) ? '0 0 30px' : (k.f / open) + ' 1 0';
      box.appendChild(n);
    });
  }
  /** Dragging a separator: the two parts beside it share their length (a fixed width stays fixed, at least 200 px). */
  function splitter(sep, node, i) {
    sep.addEventListener('pointerdown', function (e) {
      e.preventDefault(); sep.setPointerCapture(e.pointerId); sep.classList.add('on');
      var row = node.d === 'row', a = node.kids[i - 1], b = node.kids[i], ea = sep.previousSibling, eb = sep.nextSibling;
      var x0 = e.clientX, y0 = e.clientY, sa = row ? ea.offsetWidth : ea.offsetHeight, sb = row ? eb.offsetWidth : eb.offsetHeight, wa = a.w, wb = b.w, least = row ? 200 : 70;
      var open = node.kids.reduce(function (t, k) { return t + ((row && k.w != null) || (!row && minLeaf(k)) ? 0 : k.f); }, 0) || 1;
      function mv(ev) {
        var d = row ? ev.clientX - x0 : ev.clientY - y0;
        if (row && wa != null) { a.w = Math.max(least, wa + d); ea.style.flex = '0 0 ' + a.w + 'px'; }
        else if (row && wb != null) { b.w = Math.max(least, wb - d); eb.style.flex = '0 0 ' + b.w + 'px'; }
        else { var na = Math.max(least, sa + d), nb = Math.max(least, sb - d), tot = a.f + b.f; a.f = tot * na / (na + nb); b.f = tot - a.f; ea.style.flex = (a.f / open) + ' 1 0'; eb.style.flex = (b.f / open) + ' 1 0'; }
        if (world3) world3.resize();
      }
      function up() { sep.classList.remove('on'); sep.removeEventListener('pointermove', mv); sep.removeEventListener('pointerup', up); }
      sep.addEventListener('pointermove', mv); sep.addEventListener('pointerup', up);
    });
  }
  /* Moving a panel by its header. One placeholder shows where it will land, with words: half of the panel under the
     pointer (the side nearest the pointer: the panel goes beside or above or below it, sharing its place), or a strip
     along an outer edge of the dock (within 26 px of it: the panel goes across the whole width or height). Escape
     cancels. */
  var DOCK_EDGE_PX = 26, SIDE_WORDS = { left: 'left of', right: 'right of', top: 'above', bottom: 'below' };
  function startDrag(id, e) {
    var x0 = e.clientX, y0 = e.clientY, on = false, drop = null, ghost = null, title = P[id].dataset.title || id;
    function show(r, say) {
      if (!ghost) { ghost = el('div', 'dropghost'); ghost.setAttribute('aria-hidden', 'true'); ghost.appendChild(el('span', '', '')); app.appendChild(ghost); }
      ghost.hidden = false; ghost.style.left = r.left + 'px'; ghost.style.top = r.top + 'px'; ghost.style.width = r.width + 'px'; ghost.style.height = r.height + 'px';
      ghost.firstChild.textContent = say;
    }
    function where(x, y) {
      var dock = $('dock').getBoundingClientRect();
      if (x < dock.left || x > dock.right || y < dock.top || y > dock.bottom) return null;
      var edges = [['left', x - dock.left], ['right', dock.right - x], ['top', y - dock.top], ['bottom', dock.bottom - y]].sort(function (a, b) { return a[1] - b[1]; });
      if (edges[0][1] < DOCK_EDGE_PX) {
        var edge = edges[0][0], across = edge === 'top' || edge === 'bottom', thick = across ? Math.round(dock.height * 0.3) : Math.min(320, Math.round(dock.width * 0.3));
        var r = edge === 'left' ? { left: dock.left, top: dock.top, width: thick, height: dock.height } : edge === 'right' ? { left: dock.right - thick, top: dock.top, width: thick, height: dock.height }
          : edge === 'top' ? { left: dock.left, top: dock.top, width: dock.width, height: thick } : { left: dock.left, top: dock.bottom - thick, width: dock.width, height: thick };
        return { edge: edge, rect: r, say: title + (across ? ' across the whole width, ' + (edge === 'top' ? 'at the top' : 'at the bottom') : ' along the whole height, ' + (edge === 'left' ? 'at the left' : 'at the right')) };
      }
      var under = document.elementFromPoint(x, y), p = under && under.closest('#dock .panel');
      if (!p || p.dataset.id === id) return null;
      var b = p.getBoundingClientRect(), fx = (x - b.left) / b.width, fy = (y - b.top) / b.height;
      var zone = [['left', fx], ['right', 1 - fx], ['top', fy], ['bottom', 1 - fy]].sort(function (m, n) { return m[1] - n[1]; })[0][0];
      var half = zone === 'left' ? { left: b.left, top: b.top, width: b.width / 2, height: b.height } : zone === 'right' ? { left: b.left + b.width / 2, top: b.top, width: b.width / 2, height: b.height }
        : zone === 'top' ? { left: b.left, top: b.top, width: b.width, height: b.height / 2 } : { left: b.left, top: b.top + b.height / 2, width: b.width, height: b.height / 2 };
      return { target: p.dataset.id, zone: zone, rect: half, say: title + ' ' + SIDE_WORDS[zone] + ' ' + (P[p.dataset.id].dataset.title || p.dataset.id) };
    }
    function mv(ev) {
      if (!on && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 7) return;
      if (!on) { on = true; P[id].classList.add('dragging'); app.classList.add('docking'); }
      drop = maxId ? null : where(ev.clientX, ev.clientY);
      if (drop) show(drop.rect, drop.say); else if (ghost) ghost.hidden = true;
    }
    function stop() {
      window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); window.removeEventListener('keydown', key, true);
      if (ghost) ghost.remove(); ghost = null; P[id].classList.remove('dragging'); app.classList.remove('docking');
    }
    function key(ev) { if (ev.key === 'Escape' && on) { ev.preventDefault(); ev.stopPropagation(); drop = null; stop(); } }
    function up() {
      var d = drop; stop();
      if (!on) return;
      P[id]._justDragged = true; setTimeout(function () { P[id]._justDragged = false; }, 0);   // the header's click after a drag does not open a minimised panel
      if (!d || maxId) return;
      var was = find(id), extra = was && was.node.min ? { min: true } : null;
      removePanel(id);
      if (d.edge) insertEdge(id, d.edge, extra); else insertAt(d.target, id, d.zone, extra);
      renderDock();
    }
    window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up); window.addEventListener('keydown', key, true);
  }
  /* popup menus */
  var menuEl = null;
  function closeMenu() { if (menuEl) { menuEl.remove(); menuEl = null; } }
  function openMenu(anchor, build) {
    var same = menuEl && menuEl._a === anchor; closeMenu(); if (same) return;
    var m = el('div', 'menu'); m._a = anchor; build(m); app.appendChild(m); menuEl = m;
    var r = anchor.getBoundingClientRect(), ar = app.getBoundingClientRect();
    m.style.top = (r.bottom - ar.top + 4) + 'px'; m.style.left = Math.max(8, Math.min(r.left - ar.left, ar.width - m.offsetWidth - 8)) + 'px';
  }
  document.addEventListener('pointerdown', function (e) { if (menuEl && !menuEl.contains(e.target) && !menuEl._a.contains(e.target)) closeMenu(); });
  function item(m, text, fn, cls, right) { var b = el('button', cls || ''); b.type = 'button'; b.appendChild(el('span', '', text)); if (right) b.appendChild(el('span', 'muted', right)); b.addEventListener('click', function () { closeMenu(); fn(); }); m.appendChild(b); return b; }
  $('panels-btn').addEventListener('click', function () {
    openMenu($('panels-btn'), function (m) {
      Object.keys(P).forEach(function (id) { if (/^cam/.test(id) && +id.slice(3) >= (proj ? proj.cameras.length : 1)) return; if (id === 'motors' && !motorsShown()) return; var open = !!find(id); var b = item(m, P[id].dataset.title, function () { maxId = null; if (open) removePanel(id); else addPanel(id); renderDock(); }, 'peye'); b.dataset.panel = id; var eye = el('span', 'eye'); eye.innerHTML = open ? ICON.eye : ICON.eyeOff; eye.setAttribute('aria-hidden', 'true'); b.appendChild(eye); b.dataset.shown = open ? '1' : '0'; b.setAttribute('aria-pressed', String(open)); b.title = open ? 'Shown: press to hide it' : 'Hidden: press to show it'; });
    });
  });

  /* ───────── tasks ───────── */
  function saveProject(fields) { if (!proj) return Promise.resolve(); return api.put('projects/' + proj.id, fields).catch(function (e) { notify('Tulipulation', 'Could not save the project: ' + e.message); }); }
  function renderTask() { $('task-name').textContent = tasks[cur] ? tasks[cur].name : ''; renderRecs(); }
  /* The project and its task are one element (the owner's ask, 2026-11-30). Pressing it opens Project settings, the
     tasks (choose one, or add one) and Close project; the items keep the ids the three buttons had. */
  $('ptask-btn').addEventListener('click', function () {
    openMenu($('ptask-btn'), function (m) {
      if (proj) m.appendChild(el('span', 'hd', proj.name));
      item(m, 'Project settings', openSettings).id = 'pset-btn';
      m.appendChild(el('div', 'sep')); m.appendChild(el('span', 'hd', 'Task'));
      tasks.forEach(function (t, i) { item(m, t.name, function () { cur = i; proj.task = i; saveProject({ task: i }); renderTask(); }, '', i === cur ? 'current' : ''); });
      var f = document.createElement('form'); f.innerHTML = '<input type="text" placeholder="New task" aria-label="New task"><button class="btn pri" type="submit">Add</button>';
      f.addEventListener('submit', function (e) { e.preventDefault(); var v = f.querySelector('input').value.trim(); if (!v) return; tasks.push({ id: Math.random().toString(16).slice(2, 10), name: v }); cur = tasks.length - 1; proj.task = cur; saveProject({ tasks: tasks, task: cur }); closeMenu(); renderTask(); });
      m.appendChild(f);
      m.appendChild(el('div', 'sep'));
      item(m, 'Close project', closeProject, 'closep').id = 'setup-btn';
    });
  });

  /* ───────── the 3D world: drawn from what DimOS reports (joint states, the simulator's object poses, camera transforms) ───────── */
  var world3 = null, worldArm = null;
  var estop = false, replay = null, recording = null, agentBusy = false;
  var live = { joints: {}, jointsAt: 0, bodies: {}, bodiesAt: 0, tf: {}, images: [0, 0, 0, 0], imageAt: [0, 0, 0, 0], jpeg: [0, 0, 0, 0], jpegAt: [0, 0, 0, 0], raw: [false, false, false, false], tcp: null, seen: {} };

  function initWorld(armData, objData, armInfo) {
    var scene = new T.Scene(), world = new T.Group(); world.rotation.x = -Math.PI / 2; scene.add(world);   // z-up inside `world`
    var MAINONLY = 1;
    function layer(o, n) { o.traverse(function (c) { c.layers.set(n); }); return o; }
    var main = new T.WebGLRenderer({ canvas: $('main'), antialias: true });
    tune(main);
    var envMain = studio(main); scene.environment = envMain;
    // a calm dark studio: Ink overhead, a lighter graphite at the horizon, and a matte floor that fades into it
    var HORIZON = srgb([0.218, 0.218, 0.222]), INK = srgb([0.102, 0.102, 0.102]);
    scene.fog = new T.Fog(0, 3.4, 9.5); scene.fog.color.setRGB(0.218, 0.218, 0.222);   // three.js mixes fog in after tone mapping: display values
    (function () {
      var g = new T.SphereGeometry(18, 32, 24), pos = g.attributes.position, col = [], c = new T.Color();
      for (var i = 0; i < pos.count; i++) { var up = Math.max(0, pos.getY(i) / 18), t = Math.pow(Math.min(1, up / 0.75), 0.7); c.copy(HORIZON).lerp(INK, t); col.push(c.r, c.g, c.b); }
      g.setAttribute('color', new T.Float32BufferAttribute(col, 3));
      scene.add(new T.Mesh(g, new T.MeshBasicMaterial({ vertexColors: true, side: T.BackSide, fog: false, depthWrite: false, toneMapped: false })));
    })();
    var keyL = new T.DirectionalLight(0xfff1e0, 1.25); keyL.position.set(0.9, 1.9, 1.1); keyL.castShadow = true; keyL.shadow.mapSize.set(2048, 2048); keyL.shadow.bias = -0.0004; keyL.shadow.normalBias = 0.012; keyL.shadow.radius = 5;
    var sc = keyL.shadow.camera; sc.left = -1.5; sc.right = 1.5; sc.top = 1.5; sc.bottom = -1.5; sc.near = 0.3; sc.far = 5; keyL.target.position.set(0.3, 0, 0); scene.add(keyL); scene.add(keyL.target);
    var rim = new T.DirectionalLight(0xbfd8ff, 0.4); rim.position.set(-1.2, 1.0, -1.4); scene.add(rim);
    scene.add(new T.HemisphereLight(0xffffff, 0x20242a, 0.16));

    // bench: the table of scene/bench.xml (top at z = 0, x -0.15..0.75, 0.8 m wide)
    var wood = new T.MeshStandardMaterial({ color: srgb([0.5, 0.39, 0.27]), roughness: 0.78, metalness: 0 });
    var benchOnly = [], top = new T.Mesh(new T.BoxGeometry(0.9, 0.8, 0.04), wood); top.position.set(0.30, 0, -0.02); top.receiveShadow = true; top.castShadow = true; world.add(top); benchOnly.push(top);
    var steel = new T.MeshStandardMaterial({ color: srgb([0.13, 0.14, 0.16]), roughness: 0.45, metalness: 0.7 });
    [[-0.11, -0.36], [-0.11, 0.36], [0.71, -0.36], [0.71, 0.36]].forEach(function (p) { var leg = new T.Mesh(new T.BoxGeometry(0.04, 0.04, 0.7), steel); leg.position.set(p[0], p[1], -0.39); leg.castShadow = true; world.add(leg); benchOnly.push(leg); });
    var FLOOR = srgb([0.125, 0.125, 0.13]), benchOn = true;
    var floor = new T.Mesh(new T.CircleGeometry(14, 72), new T.MeshStandardMaterial({ color: FLOOR, roughness: 0.96, metalness: 0 })); floor.position.z = -0.74; floor.receiveShadow = true; world.add(floor);
    // the Dimensional symbol on the floor, from the supplied artwork (assets/dimensional-symbol.svg): a tone a little
    // lighter than the floor, flat, along the scene's x axis, clear of the table
    fetch('assets/dimensional-symbol.svg').then(function (r) { return r.text(); }).then(function (text) {
      var svg = new DOMParser().parseFromString(text, 'image/svg+xml').documentElement, vb = svg.getAttribute('viewBox').split(/[ ,]+/).map(Number);
      var cv = document.createElement('canvas'), k = 1024 / vb[2]; cv.width = 1024; cv.height = Math.ceil(vb[3] * k);
      var c = cv.getContext('2d'); c.fillStyle = '#000'; c.fillRect(0, 0, cv.width, cv.height); c.fillStyle = '#fff'; c.setTransform(k, 0, 0, k, -vb[0] * k, -vb[1] * k);
      Array.prototype.forEach.call(svg.children, function (n) {
        if (n.tagName === 'path') c.fill(new Path2D(n.getAttribute('d')));
        else if (n.tagName === 'rect') c.fillRect(+n.getAttribute('x') || 0, +n.getAttribute('y') || 0, +n.getAttribute('width'), +n.getAttribute('height'));
      });
      var tex = new T.CanvasTexture(cv); tex.anisotropy = main.capabilities.getMaxAnisotropy(); tex.generateMipmaps = true; tex.minFilter = T.LinearMipmapLinearFilter;
      var mat = new T.MeshStandardMaterial({ color: FLOOR.clone().multiplyScalar(1.58), roughness: 0.96, metalness: 0, alphaMap: tex, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
      // the first two are wholly in view from the default camera (beyond the table: nearer floor is hidden by it)
      // at the floor's height now: they load after a real arm's bench(false) has moved the floor up
      [[-0.50, 2.40, 0.70], [-2.05, 0.95, 0.5], [0.50, -1.20, 0.95], [1.90, 0.40, 0.5]].forEach(function (p) {
        var m = new T.Mesh(new T.PlaneGeometry(p[2], p[2] * vb[3] / vb[2]), mat); m.position.set(p[0], p[1], benchOn ? -0.739 : 0); m.receiveShadow = true; m.renderOrder = 1; m.userData.symbol = true; world.add(m);
      });
    }).catch(function () {});
    // the calibration tag's plate
    var tagM = new T.Mesh(new T.BoxGeometry(0.075, 0.075, 0.001), new T.MeshStandardMaterial({ color: 0xf4f4f0, roughness: 0.9 })); tagM.position.set(SCENE.tag.position[0], SCENE.tag.position[1], 0.0006); world.add(tagM); benchOnly.push(tagM);
    var tagK = new T.Mesh(new T.BoxGeometry(0.06, 0.06, 0.001), new T.MeshStandardMaterial({ color: 0x111111, roughness: 0.9 })); tagK.position.set(SCENE.tag.position[0], SCENE.tag.position[1], 0.0012); world.add(tagK); benchOnly.push(tagK);

    // robot, at its mount height
    var arm = buildArm(armData); arm.root.position.z = armInfo.mount_z || 0; arm.root.visible = false; world.add(arm.root);
    var tcp = new T.Group();   // the planning tip, as the blueprint defines it for this arm
    if (armInfo.tcp && arm.links[armInfo.tcp.link]) { tcp.position.fromArray(armInfo.tcp.xyz); tcp.rotation.set(armInfo.tcp.rpy[0], armInfo.tcp.rpy[1], armInfo.tcp.rpy[2], 'ZYX'); arm.links[armInfo.tcp.link].add(tcp); } else arm.root.add(tcp);

    // cameras: each draws its frustum where DimOS says the camera is (tf: world -> <camera>_color_optical_frame)
    var frMat = new T.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.9 });
    var optical = new T.Quaternion().setFromAxisAngle(new T.Vector3(1, 0, 0), Math.PI);   // optical frame (z forward, y down) to a camera that looks along -z
    var views = [0, 1, 2, 3].map(function (i) {
      var rig = new T.Group(), body = new T.Group(); rig.add(body);
      var d = 0.22, hh = Math.tan(T.MathUtils.degToRad(30)) * d, hw = hh * 4 / 3, cs = [[-hw, -hh], [hw, -hh], [hw, hh], [-hw, hh]], pts = [];
      cs.forEach(function (p, k) { var nx = cs[(k + 1) % 4]; pts.push(0, 0, 0, p[0], p[1], -d, p[0], p[1], -d, nx[0], nx[1], -d); });
      var g = new T.BufferGeometry(); g.setAttribute('position', new T.Float32BufferAttribute(pts, 3)); rig.add(layer(new T.LineSegments(g, frMat), MAINONLY));
      world.add(rig); rig.visible = false;
      return { rig: rig, body: body, model: null, on: false, placed: false };
    });
    function setBody(v, model) {
      if (v.model === model) return; v.model = model; while (v.body.children.length) v.body.remove(v.body.children[0]);
      if (model !== 'oak-d-s2') return;   // the only camera whose frame we know: lens along +x, up along +z
      loadArmData(model).then(function (d) {
        if (v.model !== model) return; var m = buildArm(d).root;
        m.quaternion.setFromRotationMatrix(new T.Matrix4().makeBasis(new T.Vector3(0, 0, -1), new T.Vector3(-1, 0, 0), new T.Vector3(0, 1, 0))); m.position.z = 0.0116; v.body.add(layer(m, MAINONLY));
      });
    }
    function setCameras(count, models) { views.forEach(function (v, i) { v.on = i < count; setBody(v, v.on ? (models ? models[i] : 'oak-d-s2') : null); v.rig.visible = v.on && v.placed; }); }
    /** Place camera i from a transform in the world frame: its optical frame's position and rotation. */
    function setCameraPose(i, t, q, onHand) {
      var v = views[i]; if (!v) return; var parent = onHand ? tcp : world; if (v.rig.parent !== parent) parent.add(v.rig);
      v.rig.position.set(t.x, t.y, t.z); v.rig.quaternion.set(q.x, q.y, q.z, q.w).multiply(optical); v.placed = true; v.rig.visible = v.on && shown;
    }

    // objects: drawn where the simulator says they are (body_poses)
    var objs = {};
    Object.keys(SCENE.objects || {}).forEach(function (name) {   // the bench's objects, as the scene describes them
      var o = SCENE.objects[name], geo, h;
      if (o.cylinder) { geo = new T.CylinderGeometry(o.cylinder[0], o.cylinder[0], o.cylinder[1], 32); geo.rotateX(Math.PI / 2); h = o.cylinder[1]; } else { geo = new T.BoxGeometry(o.box[0], o.box[1], o.box[2]); h = o.box[2]; }
      var mesh = new T.Mesh(geo, new T.MeshStandardMaterial({ color: srgb(o.color), roughness: 0.5, metalness: o.cylinder ? 0.4 : 0 }));
      mesh.position.z = h / 2; mesh.castShadow = true; mesh.receiveShadow = true; var node = new T.Group(); node.add(mesh); objs[name] = node;
    });
    (function () {   // the bin of scene/bench.xml: inside 15.6 x 20 cm, walls 6 cm
      var bin = new T.Group(), binM = new T.MeshStandardMaterial({ color: srgb([0.22, 0.25, 0.3]), roughness: 0.55, metalness: 0.1 });
      [[0, 0, 0.0015, 0.164, 0.208, 0.003], [-0.080, 0, 0.030, 0.004, 0.208, 0.06], [0.080, 0, 0.030, 0.004, 0.208, 0.06], [0, -0.102, 0.030, 0.156, 0.004, 0.06], [0, 0.102, 0.030, 0.156, 0.004, 0.06]].forEach(function (s) {
        var w = new T.Mesh(new T.BoxGeometry(s[3], s[4], s[5]), binM); w.position.set(s[0], s[1], s[2]); w.castShadow = true; w.receiveShadow = true; bin.add(w);
      });
      objs.bin = bin;
    })();
    Object.keys(objs).forEach(function (k) { objs[k].visible = false; world.add(objs[k]); });
    function setBody3(name, t, q) { var o = objs[name]; if (!o) return; o.position.set(t.x, t.y, t.z); o.quaternion.set(q.x, q.y, q.z, q.w); o.placed = true; o.visible = shown; }
    // Nothing of the bench is drawn at made-up values: the arm and the objects stay hidden until DimOS has said
    // where they are (hide), and appear together, already in place (show).
    var shown = false, drawn = null;
    function hide() { shown = false; drawn = null; arm.root.visible = false; Object.keys(objs).forEach(function (k) { objs[k].visible = false; objs[k].placed = false; }); views.forEach(function (v) { v.rig.visible = false; v.placed = false; }); }
    function show() { shown = true; arm.root.visible = true; Object.keys(objs).forEach(function (k) { objs[k].visible = !!objs[k].placed; }); views.forEach(function (v) { v.rig.visible = v.on && v.placed; }); }

    var cam = new T.PerspectiveCamera(38, 1, 0.05, 30); cam.position.set(1.12, 0.62, 0.92); cam.layers.enable(MAINONLY);
    var orbit = new T.OrbitControls(cam, $('main')); orbit.target.set(0.3, 0.12, 0); orbit.enableDamping = true; orbit.minDistance = 0.25; orbit.maxDistance = 6; orbit.maxPolarAngle = 1.52; orbit.screenSpacePanning = true; orbit.update();
    // The default view: the whole arm as it stands and the table with its objects, whatever the arm and the panel's shape.
    var VIEW_DIR = new T.Vector3(0.82, 0.50, 0.92).normalize(), userMoved = false, framedOnce = false;
    function frameBox() {
      arm.root.updateMatrixWorld(true);
      var box = new T.Box3().setFromObject(arm.root);
      world.updateMatrixWorld(true);
      // the arm, wherever it is, and the work area in front of it: the bin (x 0.17), the tag (y -0.21) and picks out to
      // 0.48 m; 2026-11-30 the owner asked for a closer view (until then x -0.15 to 0.75, y +-0.40: the arm looked small)
      [[-0.08, -0.28, -0.04], [0.55, 0.28, 0.10]].forEach(function (c) { box.expandByPoint(world.localToWorld(new T.Vector3(c[0], c[1], c[2]))); });
      return box;
    }
    function worstCorner(box) {
      var worst = 0, p = new T.Vector3(); cam.updateMatrixWorld(true);
      [box.min.x, box.max.x].forEach(function (x) { [box.min.y, box.max.y].forEach(function (y) { [box.min.z, box.max.z].forEach(function (z) { p.set(x, y, z).applyMatrix4(cam.matrixWorldInverse); if (p.z > -cam.near) { worst = 9; return; } p.applyMatrix4(cam.projectionMatrix); worst = Math.max(worst, Math.abs(p.x), Math.abs(p.y)); }); }); });
      return worst;
    }
    function fit() {
      var box = frameBox(), centre = box.getCenter(new T.Vector3()), lo = orbit.minDistance, hi = orbit.maxDistance;
      orbit.enableDamping = false; orbit.update(); orbit.enableDamping = true;   // drop what is left of a turn in progress
      orbit.target.copy(centre);
      for (var i = 0; i < 22; i++) {   // the nearest distance at which every corner of the box is inside, with a margin
        var d = (lo + hi) / 2; cam.position.copy(centre).addScaledVector(VIEW_DIR, d); cam.lookAt(centre); cam.updateMatrixWorld(true);
        if (worstCorner(box) > 0.95) lo = d; else hi = d;
      }
      cam.position.copy(centre).addScaledVector(VIEW_DIR, hi); cam.lookAt(centre); cam.updateMatrixWorld(true); orbit.update(); userMoved = false; framedOnce = true;
    }
    /** How much of the arm and the table is inside the view: the worst corner of their box, in screen units (1 = the edge). */
    function framed() {
      var worst = worstCorner(frameBox());
      return { worst: worst, inside: worst <= 1, moved: userMoved, target: orbit.target.toArray(), position: cam.position.toArray(), distance: cam.position.distanceTo(orbit.target) };
    }
    orbit.addEventListener('start', function () { userMoved = true; });
    function panBy(dx, dy) {   // move the view sideways and up or down by screen pixels
      var el = main.domElement, k = 2 * cam.position.distanceTo(orbit.target) * Math.tan(T.MathUtils.degToRad(cam.fov) / 2) / Math.max(1, el.clientHeight);
      var right = new T.Vector3().setFromMatrixColumn(cam.matrix, 0), up = new T.Vector3().setFromMatrixColumn(cam.matrix, 1), off = right.multiplyScalar(-dx * k).add(up.multiplyScalar(dy * k));
      cam.position.add(off); orbit.target.add(off); userMoved = true;
    }
    // Two fingers on a trackpad move the view (a pinch, which arrives with ctrlKey, and a mouse wheel zoom as before).
    $('main').addEventListener('wheel', function (e) {
      var trackpad = e.deltaMode === 0 && !e.ctrlKey && !e.metaKey && (e.deltaX !== 0 || (Math.abs(e.deltaY) < 40 && !Number.isInteger(e.deltaY)) || Math.abs(e.deltaY) < 8);
      if (!trackpad) { userMoved = true; return; }
      e.preventDefault(); e.stopImmediatePropagation(); panBy(e.deltaX, e.deltaY);
    }, { capture: true, passive: false });
    var ray = new T.Raycaster();
    $('main').addEventListener('dblclick', function (e) {   // on empty space: back to the default view
      var r = main.domElement.getBoundingClientRect(); ray.setFromCamera({ x: (e.clientX - r.left) / r.width * 2 - 1, y: -((e.clientY - r.top) / r.height) * 2 + 1 }, cam);
      var solid = [arm.root, top].concat(Object.keys(objs).map(function (k) { return objs[k]; }));
      if (!ray.intersectObjects(solid, true).length) fit();
    });

    function resize() { var box = $('mainbox'), w = box.clientWidth, h = box.clientHeight; if (!w || !h) return; main.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix(); if (framedOnce && !userMoved) fit(); }
    if (window.ResizeObserver) new ResizeObserver(resize).observe($('mainbox'));
    window.addEventListener('resize', resize);
    function paint() {
      scene.background = HORIZON.clone();
      frMat.color.set(cssv('--frustum') || '#7E9AFF').convertSRGBToLinear();
    }

    /* The run's joint zero corrections (degrees by joint, the project's joint_offsets: a real arm that reads a joint
       off). The run's model turns each joint's origin by them (tulipulation/arms.py), which is the same as drawing
       the joint at its reading plus the correction: the drawn arm, its Table gap and its tip then agree with the run. */
    var offs = {};
    function setOffsets(given) {
      offs = {};
      Object.keys(given || {}).forEach(function (k) {
        var hit = Object.keys(arm.joints).filter(function (n) { var s = n.split('/').pop(); return s === k || s === 'yam_' + k || 'yam_' + s === k; })[0];
        if (hit) offs[hit] = T.MathUtils.degToRad(Number(given[k]) || 0);
      });
      if (drawn) setJoints(drawn.name, drawn.position);
    }
    /** Joint positions by DimOS name ("arm/joint1"), as the arm reads them: the drawn arm follows them. */
    function setJoints(names, positions) {
      var known = 0; drawn = { name: names, position: Array.prototype.slice.call(positions) };
      for (var i = 0; i < names.length; i++) { var full = names[i], n = full === armInfo.gripper_joint && armInfo.gripper_asset ? armInfo.gripper_asset : arm.joints[full] ? full : full.split('/').pop(); if (arm.joints[n]) known++; arm.setQ(n, full === armInfo.gripper_joint ? drawnJaw(armInfo, positions[i]) : positions[i] + (offs[n] || 0)); }
      return known;   // how many of these joints the drawn arm has: none means they belong to another arm
    }
    var wp = new T.Vector3(), wq = new T.Quaternion(), wqi = new T.Quaternion(), eu = new T.Euler();
    /** The planning tip in the world frame (metres, degrees), from the drawn arm. */
    function tcpPose() {
      arm.root.updateMatrixWorld(true); tcp.getWorldPosition(wp); world.worldToLocal(wp); tcp.getWorldQuaternion(wq); wqi.copy(world.quaternion).invert(); wq.premultiply(wqi);
      eu.setFromQuaternion(wq, 'ZYX');
      return { x: wp.x, y: wp.y, z: wp.z, roll: T.MathUtils.radToDeg(eu.x), pitch: T.MathUtils.radToDeg(eu.y), yaw: T.MathUtils.radToDeg(eu.z), q: [wq.x, wq.y, wq.z, wq.w] };
    }
    var hooks = [];
    var frames = 0, disposed = false, frameGaps = [], lastFrame = 0;
    function frame(now) {
      if (disposed) return;
      requestAnimationFrame(frame); frames++;
      if (lastFrame) { frameGaps.push(now - lastFrame); if (frameGaps.length > 600) frameGaps.shift(); } lastFrame = now;
      hooks.forEach(function (h) { try { h(); } catch (e) { if (!frame.said) { frame.said = true; if (window.console) console.error(e); } } });   // a hook that fails must not stop the picture
      orbit.update(); main.render(scene, cam);
    }
    resize(); paint(); requestAnimationFrame(frame);
    return { resize: resize, setCameras: setCameras, setCameraPose: setCameraPose, setJoints: setJoints, setOffsets: setOffsets, setBody: setBody3, tcpPose: tcpPose, arm: arm, objs: objs, views: views, cam: cam, orbit: orbit, scene: scene, world: world, tcp: tcp, hooks: hooks, main: main, MAINONLY: MAINONLY, layer: layer,
      // the simulated bench (table, tag, objects) or, for a real arm, nothing but a floor at the arm's base
      bench: function (on) { benchOn = !!on; benchOnly.forEach(function (m) { m.visible = benchOn; }); world.children.forEach(function (m) { if (m === floor) m.position.z = benchOn ? -0.74 : -0.001; else if (m.userData && m.userData.symbol) m.position.z = benchOn ? -0.739 : 0; }); if (!benchOn) Object.keys(objs).forEach(function (k) { objs[k].visible = false; objs[k].placed = false; }); },
      hide: hide, show: show, shown: function () { return shown; }, drawnJoints: function () { return drawn; },
      frames: function () { return frames; }, frameGaps: function () { return frameGaps.slice(); }, fit: fit, framed: framed, panBy: panBy, hasJoint: function (n) { return !!arm.joints[n]; }, jointKind: function (n) { var J = arm.joints[n] || arm.joints[String(n).split('/').pop()]; return J && J.j ? J.j.type : (J && J.type) || ''; },
      dispose: function () { hooks.length = 0; disposed = true; } };
  }

  /* ───────── live: streams from the running blueprint ───────── */
  var subs = [], liveTimer = 0;
  function stopLive() { subs.forEach(function (u) { try { u(); } catch (e) {} }); subs = []; clearInterval(liveTimer); liveTimer = 0; }
  function drawImage(i, msg) {
    var cv = $('camcv' + i), w = msg.width, h = msg.height, d = msg.data; if (!w || !h || !d) return;
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; cv.style.objectFit = 'contain'; }
    var ctx = cv._ctx || (cv._ctx = cv.getContext('2d')), im = cv._im && cv._im.width === w ? cv._im : (cv._im = ctx.createImageData(w, h)), o = im.data, n = w * h;
    var bgr = /^bgr/.test(msg.encoding || ''), ch = /a8$/.test(msg.encoding || '') ? 4 : 3;
    for (var p = 0, s = 0, t = 0; p < n; p++, s += ch, t += 4) { o[t] = d[s + (bgr ? 2 : 0)]; o[t + 1] = d[s + 1]; o[t + 2] = d[s + (bgr ? 0 : 2)]; o[t + 3] = 255; }
    ctx.putImageData(im, 0, 0);
    live.images[i]++; live.imageAt[i] = performance.now(); $('camload' + i).hidden = true;
  }
  /* A camera picture as JPEG (preview.py): decoded off the main thread, the newest wins. */
  var jpegBusy = [false, false, false, false];
  function drawJpeg(i, msg) {
    live.jpegAt[i] = performance.now(); live.jpeg[i]++;
    if (jpegBusy[i] || !msg.data || !window.createImageBitmap) return;
    jpegBusy[i] = true;
    createImageBitmap(new Blob([msg.data], { type: 'image/' + (msg.format || 'jpeg') })).then(function (bm) {
      var cv = $('camcv' + i); if (cv.width !== bm.width || cv.height !== bm.height) { cv.width = bm.width; cv.height = bm.height; cv.style.objectFit = 'contain'; }
      (cv._ctx || (cv._ctx = cv.getContext('2d'))).drawImage(bm, 0, 0); if (bm.close) bm.close();
      live.images[i]++; live.imageAt[i] = performance.now(); $('camload' + i).hidden = true;
    }).catch(function () {}).then(function () { jpegBusy[i] = false; });
  }
  function cameraTopic(i) { return i === 0 ? 'color_image' : 'cam' + i + '_color_image'; }
  function cameraFrame(i) { return (i === 0 ? 'wrist_camera' : 'cam' + i) + '_color_optical_frame'; }
  /* Joint states and object poses arrive 30 to 60 times a second with uneven gaps. Drawn as they arrive, the arm
     moves in steps and a late message shows as a stutter. So the view keeps a short history and draws every frame at
     "now minus DELAY", between the two states around that moment: continuous at the display's rate, and one late
     message does not show. A jump (a reset, another project) is not smoothed over; replay draws by itself. */
  /* The 3D panel's state line: shown over a blank view until the bench can be drawn where it really is. */
  function waiting(text) { var e = $('main-load'); e.textContent = text; e.classList.remove('gone'); e.hidden = false; tulip.viewWaiting = text; }
  function revealed() { var e = $('main-load'); e.classList.add('gone'); tulip.viewWaiting = null; setTimeout(function () { if (e.classList.contains('gone')) e.hidden = true; }, 260); }
  var smooth = (function () {
    var DELAY = 70, KEEP = 40, J = [], B = {}, offset = null, on = true, last = { steps: 0 }, framedFor = false;
    function stamp(m, arrival) {   // the sender's clock moved onto ours by the smallest delay seen, so that network jitter does not move the picture
      var ts = typeof m.ts === 'number' ? m.ts * 1000 : m.header && m.header.stamp ? (m.header.stamp.sec || 0) * 1000 + (m.header.stamp.nsec || m.header.stamp.nanosec || 0) / 1e6 : 0;
      if (!ts) return arrival;
      var d = arrival - ts; if (offset === null || d < offset || d > offset + 400) offset = d; else offset += 0.002 * (d - offset);
      return ts + offset;
    }
    function reset(text) { J = []; B = {}; offset = null; framedFor = false; firstJoints = 0; last.joints = null; lastBody = {}; if (world3) world3.hide(); waiting(text || 'Starting the bench…'); }
    function joints(m, arrival) {
      var s = { t: stamp(m, arrival), name: m.name, pos: Array.prototype.slice.call(m.position) }, prev = J[J.length - 1];
      if (prev) { if (s.t <= prev.t) s.t = prev.t + 0.5; var jump = prev.pos.length !== s.pos.length || s.t - prev.t > 400; for (var i = 0; !jump && i < s.pos.length; i++) if (Math.abs(s.pos[i] - prev.pos[i]) > 0.6) jump = true; if (jump) J = []; }
      J.push(s); if (J.length > KEEP) J.shift();
    }
    function body(name, t, q, arrival, m) {
      var list = B[name] || (B[name] = []), s = { t: stamp(m, arrival), p: [t.x, t.y, t.z], q: [q.x, q.y, q.z, q.w] }, prev = list[list.length - 1];
      if (prev) { if (s.t <= prev.t) s.t = prev.t + 0.5; if (s.t - prev.t > 400 || Math.hypot(s.p[0] - prev.p[0], s.p[1] - prev.p[1], s.p[2] - prev.p[2]) > 0.08) list.length = 0; }
      list.push(s); if (list.length > KEEP) list.shift();
    }
    function around(list, t) {   // the two states around t (or the nearest one twice)
      var n = list.length; if (!n) return null; if (t >= list[n - 1].t) return [list[n - 1], list[n - 1], 0]; if (t <= list[0].t) return [list[0], list[0], 0];
      for (var i = n - 2; i >= 0; i--) if (list[i].t <= t) return [list[i], list[i + 1], (t - list[i].t) / (list[i + 1].t - list[i].t)];
      return [list[0], list[0], 0];
    }
    var qa = null, qb = null, out = [], lastBody = {};
    var firstJoints = 0, wasReplay = false;
    function tick() {
      if (replay) { wasReplay = true; return; }
      if (wasReplay) { wasReplay = false; last.joints = null; lastBody = {}; }   // the replay drew its own poses: draw the live ones again, moved or not
      if (!on || !world3) return;
      var now = performance.now(), t = now - DELAY, a = around(J, t);
      if (!world3.shown()) {
        // reveal the arm and the objects together, in place: once the first joint state and the first object poses
        // are in (a project without objects, or real hardware later, has no object poses: do not wait for ever)
        if (!J.length) { firstJoints = 0; return; }
        if (!firstJoints) firstJoints = now;
        var bodies = false; for (var any in B) { bodies = true; break; }
        if (!bodies && now - firstJoints < 1500) return;
        var a0 = around(J, t); world3.setJoints(a0[0].name, a0[0].pos);
        for (var n0 in B) { var b0 = around(B[n0], t); if (b0) world3.setBody(n0, { x: b0[0].p[0], y: b0[0].p[1], z: b0[0].p[2] }, { x: b0[0].q[0], y: b0[0].q[1], z: b0[0].q[2], w: b0[0].q[3] }); }
        world3.fit(); framedFor = true; world3.show(); revealed();
      }
      if (a) {
        out.length = a[0].pos.length; for (var i = 0; i < out.length; i++) out[i] = a[0].pos[i] + (a[1].pos[i] - a[0].pos[i]) * a[2];
        // an arm that stands still is drawn still: the simulator's joint values tremble in the sixth decimal, and a
        // redraw for that makes edges shimmer
        var moved = !last.joints || last.joints.length !== out.length; for (var m = 0; !moved && m < out.length; m++) if (Math.abs(out[m] - last.joints[m]) > 2e-4) moved = true;
        if (moved) { world3.setJoints(a[0].name, out); last.joints = out.slice(); }
        last.at = t; if (!framedFor) { framedFor = true; world3.fit(); } }
      for (var name in B) {
        var b = around(B[name], t); if (!b) continue;
        if (!qa) { qa = new T.Quaternion(); qb = new T.Quaternion(); }
        qa.fromArray(b[0].q); qb.fromArray(b[1].q); qa.slerp(qb, b[2]);
        var bx = b[0].p[0] + (b[1].p[0] - b[0].p[0]) * b[2], by = b[0].p[1] + (b[1].p[1] - b[0].p[1]) * b[2], bz = b[0].p[2] + (b[1].p[2] - b[0].p[2]) * b[2], was = lastBody[name];
        if (was && Math.abs(was[0] - bx) < 1e-4 && Math.abs(was[1] - by) < 1e-4 && Math.abs(was[2] - bz) < 1e-4 && Math.abs(was[3] * qa.x + was[4] * qa.y + was[5] * qa.z + was[6] * qa.w) > 1 - 1e-7) continue;   // it has not moved
        lastBody[name] = [bx, by, bz, qa.x, qa.y, qa.z, qa.w];
        world3.setBody(name, { x: b[0].p[0] + (b[1].p[0] - b[0].p[0]) * b[2], y: b[0].p[1] + (b[1].p[1] - b[0].p[1]) * b[2], z: b[0].p[2] + (b[1].p[2] - b[0].p[2]) * b[2] }, { x: qa.x, y: qa.y, z: qa.z, w: qa.w });
      }
    }
    return { joints: joints, body: body, tick: tick, reset: reset, last: last, DELAY: DELAY, set: function (v) { on = !!v; }, history: function () { return J.length; } };
  })();
  function goLive(p) {
    strangers = 0; tulip.wrongArm = false; shownRun = null; gone = 0;
    stopLive(); live.joints = {}; live.seen = {}; live.jointsAt = 0; live.bodies = {}; live.images = [0, 0, 0, 0]; live.jpeg = [0, 0, 0, 0]; live.raw = [false, false, false, false]; tulip.ready = false; smooth.reset();
    for (var i = 0; i < 4; i++) $('camload' + i).hidden = false;
    var info = armOf(p.arm);
    Promise.all([loadArmData(info.model), null, busReady]).then(function (d) {
      if (proj !== p) return;
      if (!world3 || worldArm !== p.arm) {
        if (world3) { world3.dispose(); var old = $('main'), fresh = old.cloneNode(false); old.parentNode.replaceChild(fresh, old); }
        world3 = initWorld(d[0], d[1], info); worldArm = p.arm; world3.hooks.push(smooth.tick); world3.hooks.push(poseTick);
        if (tulip.onWorld) tulip.onWorld(world3);
      }
      world3.setCameras(p.cameras.length, p.cameras.map(function (c) { return camOf(c.type).model; })); world3.bench(!tulip.real);
      // the joint corrections this run was started with (what the server handed it), not the project's newest
      world3.setOffsets(null);
      getJSON('api/active').then(function (a) { if (proj === p && world3) world3.setOffsets(a && a.id === (p.whole || p).id ? a.joint_offsets : null); }).catch(function () {});
      subs.push(bus.subscribe('coordinator_joint_state', function (m) {
        for (var i = 0; i < m.name.length; i++) { live.joints[m.name[i]] = m.position[i]; var sr = live.seen[m.name[i]]; if (!sr) live.seen[m.name[i]] = [m.position[i], m.position[i]]; else { if (m.position[i] < sr[0]) sr[0] = m.position[i]; if (m.position[i] > sr[1]) sr[1] = m.position[i]; } }
        live.jointsAt = performance.now(); var known = 0; for (var k = 0; k < m.name.length; k++) if (world3.hasJoint(m.name[k]) || world3.hasJoint(m.name[k].split('/').pop()) || m.name[k] === info.gripper_joint) known++;
        if (known || !m.name.length) smooth.joints(m, live.jointsAt);   // joints of an arm this page does not draw are never drawn
        // joint states of an arm this page does not draw: another project is running now, never silence
        if (m.name.length && !known) { if (++strangers === 5) { tulip.wrongArm = true; smooth.reset('Another project is running now. Switching to it…'); followActive(); } } else strangers = 0;
      }, { type: 'sensor_msgs.JointState', maxHz: 60 }));
      subs.push(bus.subscribe('body_poses', function (m) {
        var now = performance.now();
        m.transforms.forEach(function (t) { var tr = t.transform; live.bodies[t.child_frame_id] = [tr.translation.x, tr.translation.y, tr.translation.z, tr.rotation.x, tr.rotation.y, tr.rotation.z, tr.rotation.w]; smooth.body(t.child_frame_id, tr.translation, tr.rotation, now, t); });
        live.bodiesAt = now;
      }, { type: 'tf2_msgs.TFMessage', maxHz: 60 }));
      subs.push(bus.subscribe('tf', function (m) {
        m.transforms.forEach(function (t) {
          for (var i = 0; i < p.cameras.length; i++) if (t.child_frame_id === cameraFrame(i)) { live.tf[t.child_frame_id] = t; world3.setCameraPose(i, t.transform.translation, t.transform.rotation, t.header.frame_id !== 'world'); }
        });
      }, { type: 'tf2_msgs.TFMessage', maxHz: 20 }));
      p.cameras.forEach(function (c, i) {
        subs.push(bus.subscribe(cameraTopic(i) + '_jpeg', function (m) { if (replay) { live.images[i]++; return; } drawJpeg(i, m); }, { type: 'sensor_msgs.CompressedImage', maxHz: 20 }));
        // a run without the JPEG copies (an older one): the raw pictures, as before
        var rawOff = null, t = setTimeout(function () { if (proj !== p || live.jpeg[i]) return; live.raw[i] = true; rawOff = bus.subscribe(cameraTopic(i), function (m) { if (live.jpeg[i]) { if (rawOff) { rawOff(); rawOff = null; live.raw[i] = false; } return; } if (replay) { live.images[i]++; return; } drawImage(i, m); }, { type: 'sensor_msgs.Image', maxHz: 15 }); }, 3500);
        subs.push(function () { clearTimeout(t); if (rawOff) rawOff(); });
      });
      liveTimer = setInterval(pollState, 700); pollState();
      (tulip.onProject || []).forEach(function (f) { f(p); });
      tulip.ready = true; loadScene(); learnTasks();
    }).catch(function (e) { waiting('The scene could not load: ' + e.message); if (window.console) console.error(e); });
  }
  // the e-stop latch and operator hold, as the control coordinator reports them
  function pollState() {
    if (!launched || !mods.control) return;
    rpc('control', 'task_invoke', ['operator_hold', 'get_status']).then(function (s) {
      tulip.hold = s; var on = !!(s && (s.estopped || s.on)); if (on !== estop) showEstop(on);
    }).catch(function () {});
  }
  var poseT = 0;
  /** The gripper's reading in its own unit: a sliding finger in millimetres, a turning one in degrees. */
  /** The jaw's value as the drawn model takes it. DimOS's OpenYAM connections (real, mock) report joint7 open at the
      lower end of its range; the drawn model opens at the upper end: mirrored in that range (arm info `real_jaw`). */
  function drawnJaw(info, v) {
    var j = info && info.real_jaw;
    return tulip.real && j && j.open_at === 'lower' && typeof v === 'number' ? j.range[0] + j.range[1] - v : v;
  }
  function gripText(v) {
    var info = armOf(proj.arm), kind = world3 && world3.jointKind ? world3.jointKind(info.gripper_asset || info.gripper_joint) : '';
    return kind === 'prismatic' || !kind ? (v * 1000).toFixed(1) + ' mm' : T.MathUtils.radToDeg(v).toFixed(0) + '°';
  }
  function poseTick() {
    var now = performance.now(); if (now - poseT < 110 || !world3 || !proj) return; poseT = now;
    var S = world3.tcpPose(); live.tcp = S;
    var grip = armOf(proj.arm).gripper_joint; if (!(grip in live.joints)) grip = null;
    var stale = !live.jointsAt || now - live.jointsAt > 1500;
    $('pose').innerHTML = stale ? '<span style="grid-column:1 / -1">Waiting for the arm\'s joint states…</span>' :
      '<span>x <b>' + S.x.toFixed(3) + '</b></span><span>y <b>' + S.y.toFixed(3) + '</b></span><span>z <b>' + S.z.toFixed(3) + '</b></span><span>roll <b>' + S.roll.toFixed(0) + '°</b></span><span>pitch <b>' + S.pitch.toFixed(0) + '°</b></span><span>yaw <b>' + S.yaw.toFixed(0) + '°</b></span>' +
      (grip ? '<span style="grid-column:1 / -1">gripper <b>' + gripText(drawnJaw(armOf(proj.arm), live.joints[grip])) + '</b></span>' : '');
  }
  $('view-reset').addEventListener('click', function () { if (world3) world3.fit(); });
  $('det-toggle').hidden = true;   // detections overlay: wired with the agent's perception

  /* ───────── E-STOP: the control coordinator's e-stop latch and operator hold (the one the DimOS demos use) ───────── */
  function showEstop(on) {
    estop = on; if (on) { releaseAll(); }
    if (on) app.dataset.estop = '1'; else delete app.dataset.estop;
    $('stop').textContent = on ? 'CLEAR E-STOP' : 'E-STOP'; band(); drawHold();
  }
  $('stop').addEventListener('click', function () {
    if (!launched) return;
    if (!estop) {
      showEstop(true);   // shown at once; the coordinator's answer follows
      rpc('control', 'set_estop', [true]).then(pollState).catch(function (e) { notify('E-STOP', 'The e-stop call failed: ' + e.message, 'error'); band(); $('band-say').textContent = 'The e-stop call FAILED: ' + e.message; });
    } else {
      rpc('control', 'set_estop', [false]).then(function () { return rpc('control', 'task_invoke', ['operator_hold', 'acknowledge']); }).then(function () { showEstop(false); pollState(); }).catch(function (e) { notify('E-STOP', 'Could not clear the e-stop: ' + e.message, 'error'); });
    }
  });
  $('home').addEventListener('click', function () { if (away()) return; if (!mine($('home'))) return; homing = true; homingAt = performance.now(); rpc('skills', 'go_home', []).catch(function (e) { notify('Home', e.message); }).then(function () { homing = false; drawHold(); }); pollWho(); });   // DimOS's go_home skill: the stock planner moves to the home pose

  /* ───────── keyboard teleop: W A S D Q E move, the same keys with Shift rotate, [ and ] work the gripper.
     Keys become end-effector twists (world frame) on ee_twist_command and openings on gripper_command, sent only while held. ───────── */
  var TELE = 'wasdqe', keys = {};
  var LIN = 0.06, ANG = 0.5;   // m/s and rad/s while a key is held
  // on the real arm: the speeds of DimOS's own keyboard teleop (KeyboardTeleopModule: 0.05 m/s, 0.5 rad/s), not the slower ones tuned for the simulated bench
  var DIMOS_JOG = { lin: 0.05, ang: 0.5 };
  function speeds() { return tulip.speed || (tulip.real && DIMOS_JOG) || (proj && armOf(proj.arm).jog) || { lin: LIN, ang: ANG }; }
  var twistPub = null, gripPub = null, jogTimer = 0, jogSeq = 0;
  // one line in the Teleop panel when commands cannot reach DimOS even through a new publisher; nothing when they do
  function linkState(error) { var e = $('jog-err'); if (!error === e.hidden) return; e.hidden = !error; e.textContent = error ? 'Commands are not reaching DimOS (' + String(error).slice(0, 120) + '). Reload the page.' : ''; tulip.jogError = error || null; }
  var ZERO = { linear: { x: 0, y: 0, z: 0 }, angular: { x: 0, y: 0, z: 0 } };
  function stamp() { var t = Date.now() / 1000; return { seq: jogSeq++, stamp: { sec: Math.floor(t), nsec: Math.floor((t % 1) * 1e9) }, frame_id: 'world' }; }
  function twistNow() {
    var l = [0, 0, 0], a = [0, 0, 0], sh = keys.shift;
    function ax(k, v, i) { if (keys[k]) (sh ? a : l)[i] += v * (sh ? speeds().ang : speeds().lin); }
    // translate: W/S along x (forward), A/D along y (left), Q/E along z (up). Rotate: W/S pitch (about y), A/D yaw (about z), Q/E roll (about x)
    if (!sh) { ax('w', 1, 0); ax('s', -1, 0); ax('a', 1, 1); ax('d', -1, 1); ax('q', 1, 2); ax('e', -1, 2); }
    else { ax('w', 1, 1); ax('s', -1, 1); ax('a', 1, 2); ax('d', -1, 2); ax('q', 1, 0); ax('e', -1, 0); }
    return { header: stamp(), twist: { linear: { x: l[0], y: l[1], z: l[2] }, angular: { x: a[0], y: a[1], z: a[2] } } };
  }
  function anyHeld() { for (var i = 0; i < TELE.length; i++) if (keys[TELE[i]]) return true; return false; }
  function jogStart() {
    if (jogTimer) return;
    var ready = twistPub ? Promise.resolve(twistPub) : busReady.then(function (b) { return b.publisher('ee_twist_command', 'geometry_msgs.TwistStamped', { header: { frame_id: 'world' }, twist: ZERO }); }).then(function (p) { twistPub = p; return p; });
    ready.then(function (p) {
      if (jogTimer || !anyHeld()) return;
      tulip.jogs = (tulip.jogs || 0);
      jogTimer = setInterval(function () {
        if (!anyHeld() || blocked()) { jogStop(); return; }
        if (holder().who !== 'you') { yieldKeys(); return; }
        var sent = p.put(twistNow()); lastJogAt = performance.now();
        // the gateway stopped the arm because this page went quiet (its deadman): the hold is over; the next key press starts afresh
        if (sent === 'tripped') { tulip.deadmanFired = (tulip.deadmanFired || 0) + 1; releaseAll(); return; }
        linkState(sent === false ? p.status.error : null); tulip.jogs++;
      }, 20);
    });
  }
  function jogStop() { if (jogTimer) { clearInterval(jogTimer); jogTimer = 0; } if (twistPub) twistPub.stop(); }
  /* How far "open" opens: the planner's cap (planner.PlannerDoor.door_gripper_cap): below 1.0 only on the real B601,
     whose motor stalls and heats held against its open stop (arms.py). Read when a project is ready. */
  var gripCap = 1.0;
  function readGripCap() {
    gripCap = 1.0; var k = document.querySelector('.k[data-k="["]'); if (k) k.title = '';
    if (!mods.planner || !tulip.real) return;
    rpc('planner', 'door_gripper_cap').then(function (c) {
      c = Number(c); if (!(c > 0 && c <= 1)) return; gripCap = c;
      if (k && c < 1) k.title = 'Opens to ' + Math.round(c * 100) + ' %: fully open would press against the stop and heat the motor';
    }).catch(function () {});
  }
  function gripper(open) {
    if (blocked()) return;
    (gripPub ? Promise.resolve(gripPub) : busReady.then(function (b) { return b.publisher('gripper_command', 'std_msgs.Float32'); }).then(function (p) { gripPub = p; return p; })).then(function (p) { var v = open ? gripCap : 0.0, sent = p.put({ data: v }); if (sent === 'tripped') sent = p.put({ data: v }); linkState(sent === false ? p.status.error : null); tulip.grips = (tulip.grips || 0) + 1; });
  }
  function typing(e) { var t = e.target; return t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT'); }
  /* The page is not in a state to teleop at all (no project, or a dialog is open): keys do nothing and say nothing. */
  function away() { return !launched || !$('save').hidden || !$('sheet').hidden || !$('setup').hidden || !$('leave').hidden || !$('lrx').hidden || !$('lov').hidden || !$('modeask').hidden || !$('pset').hidden || !$('kitask').hidden; }
  function blocked() { return away() || estop || replay; }

  /* ───────── Who has the arm ─────────
     One answer for the whole page, taken from DimOS's own state: the control coordinator's active tasks (the twist
     task while someone jogs, the trajectory task while a plan is executed, the headset's task while its grip is held),
     its e-stop latch and operator hold, and the agent's running tool (the chat module's turn). Named: you, the agent,
     the planner, Home, the headset, another browser page, E-STOP, a replay. The teleop keys, the gripper keys and Home
     ask it; a key pressed while the arm is someone else's turns amber and sends nothing, and the strip in the 3D view
     says who has it and what can be done. */
  var activeTasks = [], taskKind = {}, homing = false, homingAt = 0, lastJogAt = 0, noKeys = {};
  function learnTasks() {
    taskKind = {}; activeTasks = [];
    if (!mods.control) return;
    rpc('control', 'list_tasks', []).then(function (names) {
      (names || []).forEach(function (name) {
        rpc('control', 'describe_task', [name]).then(function (d) {
          var streams = ((d && d.streams) || []).map(function (s) { return s[0]; }), commands = (d && d.commands) || {};
          taskKind[name] = streams.indexOf('ee_twist_command') >= 0 ? 'jog' : commands.execute && commands.cancel ? 'plan' : streams.indexOf('right_cartesian_command') >= 0 || streams.indexOf('left_cartesian_command') >= 0 ? 'headset' : '';
        }).catch(function () {});
      });
    }).catch(function () {});
  }
  function pollWho() {
    if (!launched || !mods.control) return;
    rpc('control', 'get_active_tasks', []).then(function (names) { activeTasks = names || []; if (homing && performance.now() - homingAt > 1500 && !taskOn('plan')) homing = false; drawHold(); }).catch(function () {});
  }
  setInterval(pollWho, 500);
  function taskOn(kind) { return activeTasks.some(function (t) { return taskKind[t] === kind; }); }
  function theArm() { return tulip.cameraOnly ? 'The drawn arm' : 'The arm'; }   // in Camera only no arm is connected: the words do not claim one
  function holder() {
    var st = tulip.agentStatus ? tulip.agentStatus().status : null, doing = st && st.working && st.doing, by = function (who) { return theArm() + ' is controlled by ' + who; };
    if (replay) return { who: 'replay', lead: 'This is a replay', why: 'A recording is played back: the live arm is not shown, and teleop is off.', act: 'Back to live' };
    if (estop) return { who: 'estop', lead: 'E-STOP is on', why: 'Nothing can move ' + theArm().toLowerCase() + ' until it is cleared.', act: 'Clear E-STOP' };
    if (agentBusy && doing && doing.what === 'arm') return { who: 'agent', lead: by('the agent'), why: 'It is running ' + doing.tool + '.', act: taskOn('plan') ? 'Cancel the movement' : '' };
    if (taskOn('plan')) return homing ? { who: 'home', lead: by('Home'), why: 'It is going to its home pose.', act: 'Cancel' } : agentBusy ? { who: 'agent', lead: by('the agent'), why: 'It is moving the arm.', act: 'Cancel the movement' } : { who: 'planner', lead: by('the planner'), why: 'A plan is being executed.', act: 'Cancel plan' };
    if (agentBusy) return { who: 'agent', lead: by('the agent'), why: 'It is working on a request.', act: '' };
    if (taskOn('headset')) return { who: 'headset', lead: by('the headset'), why: 'Its controller moves it while the grip is held.', act: '' };
    if (taskOn('jog') && !jogTimer && performance.now() - lastJogAt > 700) return { who: 'page', lead: by('another browser page'), why: 'Someone is jogging this project from another page.', act: '' };
    return { who: 'you', lead: tulip.cameraOnly ? 'You have the drawn arm' : 'You have the arm', why: '', act: '' };
  }
  function drawHold(flash) {
    var h = holder(), strip = $('armhold'), other = h.who !== 'you' && launched && !!proj;
    strip.hidden = !other; strip.dataset.who = h.who;
    if (other) {
      $('armhold-who').textContent = h.lead; $('armhold-why').textContent = h.why; $('armhold-act').hidden = !h.act; $('armhold-act').textContent = h.act || '';
      if (flash) { strip.classList.remove('armhold-flash'); void strip.offsetWidth; strip.classList.add('armhold-flash'); }
    }
    // the Teleop panel's line says the same thing in the same words
    $('owner').classList.toggle('busy', h.who !== 'you'); $('owner-txt').textContent = h.who === 'you' ? h.lead : h.lead + (h.who === 'agent' ? '. E-STOP halts it.' : '');
    return h;
  }
  $('armhold-act').addEventListener('click', function () {
    var h = holder();
    if (h.who === 'estop') $('stop').click();
    else if (h.who === 'replay') $('rp-exit').click();
    else if (h.act && mods.planner) rpc('planner', 'door_cancel', []).catch(function (e) { notify('Cancel', e.message); }).then(function () { homing = false; pollWho(); });
  });
  /** Is the arm this page's to move right now? If not, the pressed control turns amber and the strip says who has it. */
  function mine(control) {
    var h = drawHold();
    if (h.who === 'you') return true;
    drawHold(true);
    if (control) { control.classList.add('no'); setTimeout(function () { control.classList.remove('no'); }, 600); }
    return false;
  }
  function releaseAll() { Object.keys(keys).forEach(function (k) { if (keys[k]) press(k, false); }); Object.keys(noKeys).forEach(function (k) { press(k, false); }); jogStop(); }
  function press(k, down) {
    var b = document.querySelector('.k[data-k="' + k + '"]');
    // a key pressed while the arm is someone else's: amber for as long as it is held, and nothing is sent
    if (k !== 'shift' && down && !mine()) { noKeys[k] = true; if (b) { b.classList.remove('on'); b.classList.add('no'); } tulip.refused = (tulip.refused || 0) + 1; return; }
    if (k !== 'shift' && !down && noKeys[k]) { delete noKeys[k]; if (b) b.classList.remove('no'); return; }
    if (k === '[' || k === ']') { if (down) gripper(k === '['); }
    else keys[k] = down;
    if (b) b.classList.toggle('on', down);
    if (k === 'shift') $('kpad').classList.toggle('rot', down);
    if (TELE.indexOf(k) >= 0) { if (anyHeld()) jogStart(); else jogStop(); }
  }
  /* The arm was taken while keys were held (the agent started, E-STOP, a plan): they turn amber and stop sending. */
  function yieldKeys() { Object.keys(keys).forEach(function (k) { if (keys[k] && k !== 'shift') { keys[k] = false; noKeys[k] = true; var b = document.querySelector('.k[data-k="' + k + '"]'); if (b) { b.classList.remove('on'); b.classList.add('no'); } } }); jogStop(); drawHold(true); }
  window.addEventListener('keydown', function (e) {
    if (typing(e) || e.metaKey || e.ctrlKey || e.altKey || away()) return;
    var k = e.key.toLowerCase();
    if (k === 'shift' || k === '[' || k === ']' || (k.length === 1 && TELE.indexOf(k) >= 0)) { if (!e.repeat) press(k, true); e.preventDefault(); }
  });
  window.addEventListener('keyup', function (e) { var k = e.key.toLowerCase(); if (k === 'shift' || k === '[' || k === ']' || (k.length === 1 && TELE.indexOf(k) >= 0)) press(k, false); });
  window.addEventListener('blur', releaseAll);
  document.querySelectorAll('.k[data-k]').forEach(function (b) {
    var k = b.dataset.k;
    if (k === 'shift') { b.addEventListener('click', function () { press('shift', !keys.shift); }); return; }
    b.addEventListener('pointerdown', function (e) { e.preventDefault(); if (!away()) press(k, true); });
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (ev) { b.addEventListener(ev, function () { if (keys[k] || noKeys[k] || k === '[' || k === ']') press(k, false); }); });
  });
  document.querySelectorAll('[data-tab]').forEach(function (b) { b.addEventListener('click', function () { document.querySelectorAll('[data-tab]').forEach(function (x) { x.setAttribute('aria-selected', String(x === b)); }); document.querySelectorAll('[data-body]').forEach(function (x) { x.hidden = x.dataset.body !== b.dataset.tab; }); if (tulip.onTab) tulip.onTab(b.dataset.tab); }); });

  /* ───────── the state band ───────── */
  function band() {
    var rec = !!recording, busy = !!replay || rec || estop;
    if (replay) { $('band-what').textContent = 'REPLAY'; $('band-say').textContent = replay.name + ' · ' + replay.task; }
    else if (estop) { $('band-what').textContent = 'E-STOP'; $('band-say').textContent = 'Everything is stopped and the arm is held. Clear E-STOP to continue.'; }
    else if (rec) { $('band-what').textContent = 'RECORDING'; $('band-say').textContent = recording.name + ' · ' + (tasks[cur] ? tasks[cur].name : ''); }
    else if (tulip.cameraOnly) { $('band-what').textContent = 'CAMERA ONLY'; $('band-say').textContent = 'Real ' + camOf(((proj.cameras || [])[0] || {}).type || 'oak').name + ' · no arm is connected: the drawn arm is a stand-in and nothing on your desk moves'; }
    else if (tulip.real) { $('band-what').textContent = 'REAL'; $('band-say').textContent = tulip.real === 'mock' ? 'Mock connection: no arm is driven' : armOf(proj.arm).name + (tulip.realPort ? ' on ' + tulip.realPort : '') + ' · motors on'; }
    else { $('band-what').textContent = 'SIMULATION'; $('band-say').textContent = SIMINFO && SIMINFO.gpu === false ? 'MuJoCo · No GPU on this server: camera pictures are slower' : 'MuJoCo'; }
    $('band-mode').textContent = tulip.cameraOnly ? 'CAMERA ONLY' : tulip.real ? 'REAL' : 'SIMULATION';
    $('rp').hidden = !replay; $('rcb').hidden = !rec || estop; $('band-sp').hidden = !!replay || (rec && !estop); $('band-mode').hidden = !busy;   // the band names the mode at all times: as its label, or as this tag beside another state
     var noArm = !tulip.real || tulip.cameraOnly;   // simulation or camera only: the way to the real arm is offered
     $('band-hw').hidden = busy || !noArm;   // the mode is chosen at opening (Close project, then open it again in another)
     $('restart').hidden = busy || !proj || !launched;   // the project again, in the same mode
    for (var ti = 0; ti < 4; ti++) $('camtag' + ti).hidden = !replay;
    $('view-sub').textContent = replay ? 'recorded joint states' : tulip.real === 'real' ? "the real arm's joint states" : tulip.cameraOnly ? 'stand-in arm: no real arm is connected' : tulip.real ? 'mock joint states' : 'MuJoCo state';
    // this step of the real variant has no recorder in the run
    $('rec').disabled = !!tulip.real && !mods.episodes; $('rec').title = $('rec').disabled ? 'Recording on the real arm comes in the next step' : '';
  }

  /* ───────── recordings, poses, agent: wired in their own sections below ───────── */
  function renderRecs() { if (tulip.renderRecs) tulip.renderRecs(); }

  /* ───────── boot ───────── */
  /* Who answered, as one label for the chat and the Perception panel: the model that described the picture
     ("Moondream", "gpt-4o"), or the perception module with the models it ran ("Perception module · OWLv2 + YOLOE").
     The words come from the run's own results (src/tulipulation/answered.py); with none, only the kind is said. */
  function byLabel(by, kind) { var b = el('span', 'byl', by || (kind === 'description' ? 'No description' : 'Perception module')); b.dataset.kind = kind || ''; b.dataset.named = by ? '1' : ''; return b; }
  var tulip = window.tulip = { ready: false, live: live, rpc: rpc, api: api, byLabel: byLabel, findsWith: findsWith, describesWith: describesWith, holder: function () { return holder(); }, drawHold: function () { return drawHold(); }, activeTasks: function () { return { active: activeTasks.slice(), kinds: taskKind }; }, seeing: function () { return proj ? proj.perception : null; }, lookFor: lookFor, setLookFor: setLookFor, sceneThings: function () { return sceneThings; }, detectors: function () { return DETECTORS; }, openSettings: function () { openSettings(); }, band: function () { band(); }, http: http, GW: GW, mods: function () { return mods; }, state: function () { return { project: proj && proj.id, launched: launched, estop: estop, replay: !!replay, recording: !!recording, task: tasks[cur] && tasks[cur].name, layout: layout, max: maxId }; }, world: function () { return world3; },
    ctx: { $: $, el: el, fmt: fmt, slug: slug, mb: mb, wait: wait, ICON: ICON, openMenu: openMenu, closeMenu: closeMenu, item: item, notify: notify, band: band, blocked: blocked, saveProject: saveProject, busReady: busReady, renderTask: renderTask,
      get proj() { return proj; }, get tasks() { return tasks; }, get cur() { return cur; }, get estop() { return estop; }, get launched() { return launched; },
      get replay() { return replay; }, set replay(v) { replay = v; }, get recording() { return recording; }, set recording(v) { recording = v; }, get agentBusy() { return agentBusy; }, set agentBusy(v) { var was = agentBusy; agentBusy = !!v; if (agentBusy && !was) yieldKeys(); if (agentBusy !== was) drawHold(); }   /* the agent took the arm: keys that were held stop sending and turn amber (said once, when it starts: the chat sets this at every poll) */ } };
  tulip.relaunch = function () {
    // a restart switches a real arm's motors off for a moment: never done by the app on its own
    if (tulip.real === 'real') { notify('Tulipulation', 'Not while the real arm is connected: a restart would switch its motors off and the arm would drop. Fold it (Home), then use Restart.'); return; }
    if (!proj) return; var p = proj.whole || proj; launched = false; stopLive(); tulip.ready = false; smooth.reset('Starting ' + p.name + '…'); startLaunch(p, tulip.cameraOnly ? { real: 'camera' } : {}); };
  /* ───────── follow the project that is running: another page, or a restart from one, may have changed it ───────── */
  var shownRun = null, gone = 0, strangers = 0, followBusy = false, leaving = false;
  function dropProject() {   // stop showing a project without stopping anything in DimOS
    smooth.reset('No project is running.');
    launched = false; stopLive(); proj = null; tulip.ready = false; recording = null; replay = null; delete app.dataset.rec; delete app.dataset.replay;
    ['leave', 'save', 'calib'].forEach(function (id) { if ($(id)) $(id).hidden = true; });
    band();
  }
  function switchTo(id, why) {
    return loadCatalog().then(function () {
      var p = PROJECTS.find(function (x) { return x.id === id; });
      dropProject(); renderSetup();
      if (!p) { $('setup').hidden = false; tab('open'); return; }   // nothing this page knows: the projects. Otherwise the overlay, over the workbench
      tulip.followed = { id: id, why: why, at: Date.now() };
      wasInAt = Date.now();   // should joining fall back to the home (the other run was not up yet), the home follows with its countdown
      startLaunch(p, { attach: true });
    });
  }
  var wasInAt = 0, followCount = null;
  function followActive() {
    if (!tulip.booted || tulip.launching || followBusy) return;
    followBusy = true;
    Promise.all([http('GET', GW + 'active'), api.get('active'), api.get('run').catch(function () { return null; })]).then(function (r) {
      var foreign = byChecks(r[2]);
      var st = r[0], act = r[1] || {}, ours = st.blueprint === tulip.blueprint, starting = !!(st.launch && st.launch.phase === 'starting'), running = ours && st.running && !starting;
      if (tulip.launching) return;
      if (leaving) { if (!running && !(ours && starting)) leaving = false; return; }
      if (launched) {
        if (!running && !(ours && starting)) {   // nothing of ours runs any more: back to the projects
          if (++gone >= 2) { gone = 0; dropProject(); renderSetup(); $('setup').hidden = false; tab('open'); tulip.followed = { id: null, why: 'stopped', at: Date.now() }; wasInAt = Date.now(); }
          return;
        }
        gone = 0;
        // what runs now is another run than the one this page is in, and it was started by the checks: a person's page
        // does not follow into it. It goes to the home, which says that a check is running.
        if (foreign && (st.runId !== shownRun || act.id !== proj.id || !running)) { dropProject(); renderSetup(); $('setup').hidden = false; tab('open'); tulip.followed = { id: null, why: 'checks', at: Date.now() }; return; }
        if (!running) return switchTo(act.id, 'restarting');             // being started again (from another page)
        if (shownRun === null) { if (act.id === proj.id) { shownRun = st.runId; return; } return switchTo(act.id, 'other project'); }
        if (st.runId !== shownRun || act.id !== proj.id) return switchTo(act.id, act.id !== proj.id ? 'other project' : 'restarted');
      } else if (!$('setup').hidden && $('lov').hidden && $('modeask').hidden && $('sheet').hidden) {
        // On the home: a project that is running (started from another page, or left running) is shown at the top,
        // with Open and Stop. It is never opened by itself here: only on arriving at the app, after the countdown.
        var up = (running || (ours && starting)) && act.id ? PROJECTS.find(function (x) { return x.id === act.id; }) : null;
        // A page that was inside a project a moment ago, whose project was stopped and replaced from another page,
        // follows to what runs now, the same way an arriving page does: shown, counted down, one press to stay.
        var follow = up && !foreign && wasInAt && Date.now() - wasInAt < 120000 && !(homeRun && homeRun.p.id === up.id);
        if (follow) { wasInAt = 0; followCount = { id: up.id, why: 'other project' }; }
        if (up) showRun(up, st, act, !!follow, foreign);
        else if (running || (ours && starting)) loadCatalog();            // a project this page has not heard of yet
        else if (homeRun) hideRun();
      }
    }).catch(function () {}).then(function () { followBusy = false; });
  }
  setInterval(followActive, 1500);
  /* The real arm's motor temperatures (b601_connection.py): the hottest motor in a line of the Teleop panel, every
     motor in its tooltip. Amber above 60, red above 75 degrees C: thresholds chosen by this app. */
  var TEMP_WARM = 60, TEMP_HOT = 75;
  function motorLine(r) {
    var e = $('motor-temps'), ms = (r && r.ok && r.motors) || [];
    if (!ms.length) { e.hidden = !(r && tulip.real === 'real'); e.textContent = r && !r.ok ? 'Motor temperatures: ' + (r.why || 'not read') : ''; e.className = 'mtemp'; return; }
    var top = null;
    ms.forEach(function (m) { var t = Math.max(m.mos_c == null ? -99 : m.mos_c, m.rotor_c == null ? -99 : m.rotor_c); if (!top || t > top.t) top = { m: m, t: t }; });
    var zero = ms.every(function (m) { return !m.mos_c && !m.rotor_c; });
    e.hidden = false;
    e.textContent = zero ? 'Motor temperatures: all read as 0 °C' : 'Hottest motor: ' + top.m.joint + ' ' + top.t + ' °C';
    e.className = 'mtemp' + (top.t > TEMP_HOT ? ' hot' : top.t > TEMP_WARM ? ' warm' : '');
    e.title = ms.map(function (m) { return m.joint + ': MOSFET ' + m.mos_c + ' °C, rotor ' + m.rotor_c + ' °C' + (m.torque_nm == null ? '' : ', torque ' + m.torque_nm.toFixed(2) + ' N·m'); }).join('\n')
      + (function () { var g = ms.filter(function (m) { return m.joint === 'gripper'; })[0]; return g && g.torque_nm != null ? '\nGripper torque ' + g.torque_nm.toFixed(2) + ' N·m' + (Math.abs(g.velocity_rad_s || 0) < 0.05 && Math.abs(g.torque_nm) > 0.2 ? ' while still: pressing on something (or against a stop)' : '') : ''; })() + '\nAmber above ' + TEMP_WARM + ' °C, red above ' + TEMP_HOT + ' °C: thresholds chosen by Tulipulation, not Damiao\'s limits.';
  }
  tulip.motorLine = motorLine;
  // (registered here, after window.tulip exists: a load-time error here would leave the page empty)
  tulip.gripCap = function () { return gripCap; };
  tulip.onProject = (tulip.onProject || []).concat([function () { setTimeout(readGripCap, 500); }]);
  setInterval(function () {
    if (!mods.motors || tulip.real !== 'real' || document.hidden) { if (!mods.motors) $('motor-temps').hidden = true; return; }
    rpc('motors', 'motor_temperatures').then(motorLine).catch(function () {});
  }, 2000);
  tulip.modsAll = function () { return classes; };
  tulip.smooth = smooth;
  /** The arm cards' models as drawn: joint values and how often each was drawn (for checks). */
  tulip.previews = function () { var out = {}; if (pv) for (var id in pv.cards) out[id] = { q: (pv.cards[id].q || []).slice(), draws: pv.cards[id].draws || 0, hovered: pv.hover === id }; return out; };
  tulip.pubs = function () { return { twist: twistPub, grip: gripPub }; };
  tulip.dockTree = function () { return JSON.parse(JSON.stringify(layout)); };
  tulip.ctx.buildArm = buildArm; tulip.ctx.loadArmData = loadArmData; tulip.ctx.armOf = armOf; tulip.ctx.T = T; tulip.ctx.live = live;
  renderDock(); band();
  if (!T) { $('main-load').textContent = 'The 3D view could not load here.'; }
  initPreviews();
  // A slow server: after a third of a second the home shows with skeleton rows in the list's own place, so that
  // nothing moves when the projects arrive. (A fast one never shows them: the list is drawn filled, once.)
  setTimeout(function () { if (!tulip.booted && !tulip.launching && $('lov').hidden) $('setup').dataset.state = 'home'; }, 320);
  // The home's words are drawn in their own faces from the first time they show: the page waits for the fonts (a
  // moment at most) before it shows the name, and before it shows the rest (homeFonts, used by the first screen).
  var homeFonts = Promise.race([document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve(), wait(400)]).then(function () { delete $('setup').dataset.fonts; });
  loadCatalog().then(function () {
    renderSetup();
    // a blueprint of ours already running (the page was reloaded): join it instead of asking for a project again
    return Promise.all([http('GET', GW + 'active'), api.get('active'), api.get('run').catch(function () { return null; })]).then(function (r) {
      var st = r[0], act = r[1], foreign = byChecks(r[2]);
      var p = act && act.id && PROJECTS.find(function (x) { return x.id === act.id; });
      // The first screen is decided here, once: a project that is already running is joined (the home never shows),
      // otherwise the home with its list, already filled. Until now only the mark was on the screen.
      // Arriving while a project is already running: it is said first (the home, with the project at the top) and
      // opened after five seconds unless the person says otherwise. Opening it here is only ever joining it.
      var up = st.blueprint === tulip.blueprint && (st.running || (st.launch && st.launch.phase === 'starting')) && p;
      return homeFonts.then(function () { tab.fresh = true; tab('open'); if (up) showRun(p, st, act, !foreign, foreign); tulip.booted = true; });
    });
  }).catch(function (e) { showProgress(); launchFail(++launchRun, 'the app\'s server did not answer (' + e.message + ')'); });
})();
