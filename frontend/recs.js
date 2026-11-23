/* Tulipulation: episodes. Record / Finish / Discard drive DimOS's EpisodeMonitorModule; a saved episode is cut out of
   the recorder's session into its own recording file by the app's server, which also lists, renames, replays and
   exports them (LeRobot export runs `dimos imitation prepare`). */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, api = tulip.api, rpc = tulip.rpc;
  var episodes = [], dir = '', recTimer = 0, pending = null, kept = {};
  // the cloud slot's own icons (the design page's): a cloud that waits, the arrow of a link that leads elsewhere, retry
  var CLOUD = 'M4.6 12.5h6.9a2.9 2.9 0 0 0 .4-5.8 4 4 0 0 0-7.7 1.1 2.4 2.4 0 0 0 .4 4.7z';
  function svg(ds) { return '<svg viewBox="0 0 16 16" aria-hidden="true">' + ds.map(function (d) { return '<path d="' + d + '"/>'; }).join('') + '</svg>'; }
  var UP = { wait: svg([CLOUD, 'M6.1 9.7h.01M8 9.7h.01M9.9 9.7h.01']), ne: svg(['M5 11l6-6', 'M6.4 5H11v4.6']), retry: svg(['M12.4 8a4.4 4.4 0 1 1-1.3-3.1', 'M12.5 2.9v2.3h-2.3']) };
  var lastPct = {}, lastState = {};
  function taskOf(id) { return (C.tasks || []).find(function (t) { return t.id === id; }); }
  function curTask() { return C.tasks[C.cur]; }
  function countFor(taskId) { return episodes.filter(function (e) { return e.task_id === taskId; }).length; }

  function load() {
    if (!C.proj) { episodes = []; render(); return Promise.resolve(); }
    return api.get('projects/' + C.proj.id + '/episodes').then(function (r) { episodes = r.episodes; dir = r.dir; render(); }).catch(function (e) { $('rlist').innerHTML = ''; $('rlist').appendChild(el('div', 'empty', 'Could not read the episodes: ' + e.message)); });
  }

  /* ───────── recording ───────── */
  function recUI(on) {
    var app = $('app'); if (on) app.dataset.rec = '1'; else delete app.dataset.rec;
    $('rec').classList.toggle('on', on); $('rec-txt').textContent = on ? 'Finish episode' : 'Record episode'; if (!on) { $('rec-time').textContent = '0:00'; $('rec-time').classList.remove('near'); } C.band();
  }
  // the episode's clock; near the session limit it also says how long the episode can still go on
  function recClock() {
    var r = C.recording, t = C.fmt((performance.now() - r.t0) / 1000);
    if (r.warned && r.endsAt) t += ' · ends in ' + C.fmt(Math.max(0, (r.endsAt - performance.now()) / 1000));
    $('rec-time').textContent = t; $('rec-time').classList.toggle('near', !!r.warned);
  }
  function startRec() {
    if (!C.launched || C.replay || C.recording || C.estop) return;
    if (!tulip.mods().episodes) { C.notify('Recording', 'This project runs without the episode recorder.'); return; }
    $('rec').disabled = true;
    rpc('episodes', 'command', ['start']).then(function (st) {
      $('rec').disabled = false;
      if (!st || st.state !== 'recording') throw new Error('the episode monitor did not start (' + (st && st.state) + ')');
      C.recording = { start: st.ts, t0: performance.now(), name: 'Episode ' + (countFor(curTask().id) + 1), task: curTask() };
      recUI(true);
      recTimer = setInterval(function () { if (C.recording) recClock(); }, 250);
    }).catch(function (e) { $('rec').disabled = false; C.notify('Recording', 'Could not start the episode: ' + e.message); });
  }
  function finishRec(endedAt) {
    var r = C.recording; if (!r || pending) return;
    clearInterval(recTimer);
    var end = typeof endedAt === 'number' ? endedAt : Date.now() / 1000, thumb = '';
    try { thumb = $('camcv0').toDataURL('image/jpeg', 0.8); } catch (e) {}
    pending = { rec: r, end: end };
    $('save-name').value = r.name; $('save-note').value = ''; $('save-thumb').src = thumb;
    $('sv-task').textContent = r.task.name; $('sv-dur').textContent = (end - r.start).toFixed(1) + ' s'; $('sv-size').textContent = '…';
    $('sv-streams').innerHTML = '<tr><td colspan="4">Reading the recording…</td></tr>'; $('save-yes').disabled = true; $('sv-warn').hidden = true;
    pathFor(r.name); $('save').hidden = false; $('save-name').focus(); $('save-name').select();
    api.post('recording/preview', { start: r.start, end: end }).then(function (info) {
      if (!pending) return; pending.info = info;
      if (info.end && info.end < pending.end) pending.end = info.end;   // it was ended at the session limit
      $('sv-dur').textContent = info.duration.toFixed(1) + ' s'; $('sv-size').textContent = C.mb(info.bytes);
      $('sv-streams').innerHTML = '';
      info.streams.forEach(function (s) { var tr = document.createElement('tr'); tr.dataset.stream = s.name; [s.name, s.type, s.rate + ' Hz', s.count.toLocaleString('en-US')].forEach(function (c) { tr.appendChild(el('td', '', c)); }); $('sv-streams').appendChild(tr); });
      if (info.warnings.length) { $('sv-warn').hidden = false; $('sv-warn').textContent = 'Warnings: ' + info.warnings.join('; '); }
      $('save-yes').disabled = false;
    }).catch(function (e) { if (!pending) return; $('sv-streams').innerHTML = ''; var tr = document.createElement('tr'); tr.appendChild(el('td', '', 'Could not read the recording: ' + e.message)); $('sv-streams').appendChild(tr); });
  }
  function endRecording() { clearInterval(recTimer); C.recording = null; pending = null; recUI(false); }
  function discard() {
    if (!C.recording) return;
    $('save').hidden = true;
    rpc('episodes', 'command', ['discard']).catch(function (e) { C.notify('Recording', 'Discard failed: ' + e.message); }).then(endRecording);
  }
  function save() {
    if (!pending) return Promise.resolve();
    var p = pending, body = { task_id: p.rec.task.id, name: $('save-name').value.trim() || p.rec.name, note: $('save-note').value.trim(), start: p.rec.start, end: p.end };
    $('save-yes').disabled = true; $('save-yes').textContent = 'Saving…';
    return rpc('episodes', 'command', ['save']).then(function () { return api.post('projects/' + C.proj.id + '/episodes', body); }).then(function (e) {
      $('save-yes').textContent = 'Save episode'; $('save').hidden = true; endRecording(); return load().then(function () { return e; });
    }).catch(function (e) { $('save-yes').disabled = false; $('save-yes').textContent = 'Save episode'; $('sv-warn').hidden = false; $('sv-warn').textContent = 'Could not save: ' + e.message; });
  }
  $('rec').addEventListener('click', function () { if (C.recording) finishRec(); else startRec(); });
  $('rec-finish').addEventListener('click', finishRec); $('rec-discard').addEventListener('click', discard);
  function pathFor(name) { $('sv-path').textContent = (dir || '') + '/' + C.slug(curTask().name) + '--' + C.slug(name) + '.db'; }
  $('save-name').addEventListener('input', function () { pathFor($('save-name').value || 'episode'); });
  $('save-no').addEventListener('click', discard);
  $('save-yes').addEventListener('click', save);
  $('r-task').addEventListener('change', render); $('r-sort').addEventListener('change', render);

  /* ───────── the list: the fields of Desktop's Recordings app ───────── */
  function inlineForm(anchor, value, placeholder, done) {
    C.openMenu(anchor, function (m2) {
      var f = document.createElement('form'); f.innerHTML = '<input type="text"><button class="btn pri" type="submit">Save</button>';
      var inp = f.querySelector('input'); inp.value = value; inp.placeholder = placeholder; inp.setAttribute('aria-label', placeholder);
      f.addEventListener('submit', function (ev) { ev.preventDefault(); C.closeMenu(); done(inp.value.trim()); }); m2.appendChild(f); setTimeout(function () { inp.select(); }, 0);
    });
  }
  function day(t) { var d = new Date(t * 1000), n = new Date(); return d.toDateString() === n.toDateString() ? 'Today' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }); }
  function render() {
    var list = $('rlist'); if (!C.proj) { list.innerHTML = ''; return; }
    var all = $('r-task').value === 'all', t = curTask(), rows = episodes.filter(function (e) { return all || (t && e.task_id === t.id); });
    var by = $('r-sort').value;
    rows.sort(function (a, b) { return by === 'size' ? b.size - a.size : by === 'duration' ? b.duration - a.duration : by === 'name' ? a.name.localeCompare(b.name, undefined, { numeric: true }) : b.created - a.created; });
    $('recs-sub').textContent = rows.length + (rows.length === 1 ? ' episode' : ' episodes');
    $('r-path').textContent = dir ? dir + '/' : ''; $('r-path').title = dir ? 'This project\'s recordings are in ' + dir + '/' : '';
    list.innerHTML = '';
    if (!rows.length) { list.appendChild(el('div', 'empty', 'No episodes for this task yet. Press Record episode, do the task once, then Finish.')); return; }
    var lastDay = null;
    rows.forEach(function (e) {
      if (by === 'date' && day(e.created) !== lastDay) { lastDay = day(e.created); list.appendChild(el('div', 'rsec', lastDay)); }
      var playing = C.replay && C.replay.id === e.id, row = el('div', 'rrow' + (playing ? ' playing' : '')); row.dataset.episode = e.id;
      var im = document.createElement('img'); im.alt = ''; if (e.exists) im.src = 'api/projects/' + C.proj.id + '/episodes/' + e.id + '/thumb'; row.appendChild(im);
      // an episode recorded without a camera has no picture: its place says so instead of showing a broken image
      im.addEventListener('error', function () { var none = document.createElement('span'); none.className = 'noimg'; none.textContent = 'no picture'; none.title = 'This episode has no camera pictures.'; im.replaceWith(none); });
      var mid = el('div', ''); mid.style.minWidth = '0';
      var nm = el('div', 'nm'); nm.appendChild(el('span', 'ename', e.name)); if (all) nm.appendChild(el('span', 'tg', e.task)); if (!e.exists) nm.appendChild(el('span', 'tg', 'file missing')); mid.appendChild(nm);
      var w = (e.warnings || []).length, meta = el('div', 'meta', (e.mode === 'real' ? 'real · ' : e.mode === 'mock' ? 'mock · ' : 'simulated · ') + new Date(e.created * 1000).toTimeString().slice(0, 5) + ' · ' + e.duration.toFixed(1) + ' s · ' + C.mb(e.size) + ' · ' + e.streams.length + ' streams · ' + w + (w === 1 ? ' warning' : ' warnings'));
      meta.title = (e.warnings || []).join('\n') + '\n' + e.streams.map(function (s) { return s.name + ': ' + s.count; }).join('\n'); mid.appendChild(meta);
      if (e.note) mid.appendChild(el('div', 'note', e.note));
      row.appendChild(mid);
      var cs = tulip.cloud ? tulip.cloud.of(e.path, e.cloud) : { state: 'none' }, signed = !!(tulip.cloud && tulip.cloud.signedIn());
      // what the cloud answered for this upload is kept with the episode (once): the mark and its link survive a reload and a rename
      if (cs.state === 'done' && cs.uploadId && !(e.cloud && e.cloud.upload_id === cs.uploadId) && !kept[e.id + cs.uploadId]) { kept[e.id + cs.uploadId] = true; api.put('projects/' + C.proj.id + '/episodes/' + e.id, { cloud: { upload_id: cs.uploadId, console: cs.page, uploaded_at: cs.at } }).then(function (saved) { e.cloud = saved.cloud; }).catch(function () { delete kept[e.id + cs.uploadId]; }); }
      /* The cloud, in the row (the owner's choice of 2026-11-23 from cloud-flow-variations: the written Upload button
         of U2, everything else from U3). Not uploaded: a small "Upload" button. Queued: an empty track along the row's
         bottom edge. Uploading: a Cobalt line growing along that edge under a slow shimmer, the percent where the
         button was. Uploaded: the line flashes Verdant once; at rest a plain grey arrow that opens this recording in
         the console. Failed: the line stops in Ember where it failed, the reason in the row, retry where the button
         was. Signed out: the same button, off, with the reason in its tooltip. */
      var pct = Math.round((cs.progress || 0) * 100);
      if (cs.state === 'uploading') meta.textContent += ' · uploading';
      else if (cs.state === 'queued') meta.textContent += ' · waiting to upload';
      else if (cs.state === 'done') meta.textContent += ' · in cloud'; else if (cs.state === 'failed') meta.textContent += ' · upload failed' + (cs.progress ? ' at ' + pct + '%' : '');
      if (cs.state === 'failed' || (cs.state === 'queued' && cs.waiting)) {   // the reason, in the list itself
        var why = el('div', 'note upwhy', cs.state === 'failed' ? 'Upload failed: ' + cs.error + '.' : 'Waiting: ' + cs.waiting + '.'); why.dataset.cloud = cs.state; mid.appendChild(why);
      }
      row.dataset.cloud = cs.state; row.dataset.cloudKey = cloudKey(cs, signed);
      if (cs.state === 'queued' || cs.state === 'uploading' || cs.state === 'failed') {
        var line = el('i', 'upline'), fill = el('i', ''); line.setAttribute('aria-hidden', 'true'); line.appendChild(fill); row.appendChild(line);
        // the line grows from where it was at the last look, not from nothing, when the row is drawn again
        var from = cs.state === 'queued' ? 0 : lastPct[e.path] != null && cs.state === 'uploading' ? lastPct[e.path] : pct;
        row.style.setProperty('--p', from); if (from !== pct) requestAnimationFrame(function () { row.style.setProperty('--p', pct); });
      }
      if (cs.state === 'uploading') lastPct[e.path] = pct;
      // it has just arrived in the cloud (this page saw it uploading): the line's one flash
      if (cs.state === 'done' && (lastState[e.path] === 'uploading' || lastState[e.path] === 'queued')) { row.classList.add('upjust'); row.addEventListener('animationend', function () { row.classList.remove('upjust'); }); delete lastPct[e.path]; }
      lastState[e.path] = cs.state;
      var acts = el('div', 'acts'), cu;
      if (cs.state === 'uploading') { cu = el('span', 'uppct'); cu.appendChild(el('span', '', pct + '%')); cu.title = 'Uploading to Dimensional Cloud'; cu.setAttribute('role', 'status'); }
      else if (cs.state === 'queued') { cu = el('span', 'ib still'); cu.innerHTML = UP.wait; cu.title = 'Waiting to upload'; }
      else if (cs.state === 'done') {
        // a plain arrow: the link to this recording in the console (a new tab); it needs no sign-in here
        cu = el('button', 'ib uplink'); cu.innerHTML = UP.ne; cu.disabled = !cs.link; cu.title = tulip.cloud.says(cs);
        if (cs.link) { cu.dataset.link = cs.link; cu.dataset.exact = cs.exact ? '1' : ''; cu.setAttribute('role', 'link'); }
        cu.addEventListener('click', function () { tulip.cloud.view(e.path, e.cloud); });
      } else if (cs.state === 'failed') {
        cu = el('button', 'ib upbad'); cu.innerHTML = UP.retry; cu.disabled = !signed || !e.exists; cu.title = signed ? 'Try the upload again' : 'Sign in to Dimensional Cloud to try again';
        cu.addEventListener('click', function () { tulip.cloud.upload(e.path); });
      } else {
        cu = el('button', 'upbtn', 'Upload'); cu.disabled = !signed || !e.exists;
        cu.title = !e.exists ? 'The episode\'s file is missing' : signed ? 'Upload to Dimensional Cloud' : 'Sign in to Dimensional Cloud to upload';
        cu.addEventListener('click', function () { tulip.cloud.upload(e.path); });
      }
      cu.dataset.act = 'upload'; cu.dataset.cloud = cs.state; cu.setAttribute('aria-label', cu.title + ': ' + e.name); acts.appendChild(cu);
      var pl = el('button', 'ib'); pl.innerHTML = C.ICON.play; pl.dataset.act = 'replay'; pl.disabled = !e.exists; pl.setAttribute('aria-label', 'Replay ' + e.name); pl.addEventListener('click', function () { startReplay(e); }); acts.appendChild(pl);
      var mo = el('button', 'ib'); mo.innerHTML = C.ICON.more; mo.dataset.act = 'more'; mo.setAttribute('aria-label', 'More for ' + e.name);
      mo.addEventListener('click', function () {
        C.openMenu(mo, function (m) {
          var base = 'projects/' + C.proj.id + '/episodes/' + e.id;
          C.item(m, 'Rename', function () { inlineForm(mo, e.name, 'Name', function (v) { if (v) api.put(base, { name: v }).then(load).catch(function (x) { C.notify('Rename', x.message); }); }); }).dataset.menu = 'rename';
          C.item(m, 'Edit note', function () { inlineForm(mo, e.note || '', 'Note', function (v) { api.put(base, { note: v }).then(load); }); }).dataset.menu = 'note';
          C.item(m, 'Duplicate', function () { api.post(base + '/duplicate').then(load).catch(function (x) { C.notify('Duplicate', x.message); }); }).dataset.menu = 'duplicate';
          m.appendChild(el('div', 'sep'));
          C.item(m, 'Copy the file\'s path', function () { try { navigator.clipboard.writeText(e.path); } catch (x) {} }, '', '.db');
          C.item(m, 'Export this task to LeRobot', function () { openExport(e.task_id); });
          m.appendChild(el('div', 'sep'));
          var up = C.item(m, cs.state === 'done' ? 'Uploaded to Dimensional Cloud' : 'Upload to Dimensional Cloud', function () { tulip.cloud.upload(e.path); }, '', signed ? '' : 'sign in'); up.dataset.menu = 'upload'; up.disabled = !signed || !e.exists || cs.state !== 'none' && cs.state !== 'failed';
          var vw = C.item(m, 'View in Dimensional Cloud', function () { tulip.cloud.view(e.path, e.cloud); }, '', cs.state === 'done' && cs.link ? '↗' : 'not uploaded'); vw.dataset.menu = 'view'; vw.disabled = !(cs.state === 'done' && cs.link);
          m.appendChild(el('div', 'sep'));
          C.item(m, 'Delete', function () { if (C.replay && C.replay.id === e.id) stopReplay(); api.del(base).then(load); }, 'danger').dataset.menu = 'delete';
        });
      });
      acts.appendChild(mo); row.appendChild(acts); list.appendChild(row);
    });
  }

  /* ───────── replay: the recorded joint states, object poses and pictures, drawn in the same panels ───────── */
  var rp = null;
  function b64(s) { var b = atob(s), u = new Uint8Array(b.length); for (var i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return u; }
  function startReplay(e) {
    if (C.recording || !tulip.world()) return;
    if (rp) stopReplay(true);
    var base = 'api/projects/' + C.proj.id + '/episodes/' + e.id;
    C.replay = { id: e.id, name: e.name, task: e.task, loading: true };
    $('app').dataset.replay = '1'; $('rp-play').textContent = 'Pause'; $('rp-time').textContent = 'Loading…'; C.band(); render(); lock(true);
    Promise.all([tulip.http('GET', base + '/samples?stream=coordinator_joint_state&max_hz=30'), tulip.http('GET', base + '/samples?stream=body_poses&max_hz=30'), C.busReady]).then(function (r) {
      if (!C.replay || C.replay.id !== e.id) return;
      var msgs = r[2].app.msgs, J = msgs.lookup('sensor_msgs.JointState'), F = msgs.lookup('tf2_msgs.TFMessage');
      var joints = r[0].data.map(function (d) { var m = J.decode(b64(d)); return { name: m.name, position: Array.from(m.position) }; });
      var bodies = r[1].data.map(function (d) { return F.decode(b64(d)).transforms.map(function (t) { return [t.child_frame_id, t.transform.translation, t.transform.rotation]; }); });
      rp = { e: e, base: base, jt: r[0].ts, joints: joints, bt: r[1].ts, bodies: bodies, t: 0, dur: e.duration, playing: true, last: performance.now(), frameAt: -1, img: new Image(), busy: false, frames: 0 };
      C.replay.loading = false; tulip.replayState = rp;
      tulip.world().hooks.push(tick);
    }).catch(function (x) { C.notify('Replay', 'Could not read the recording: ' + x.message); stopReplay(); });
  }
  function nearest(ts, t) { var lo = 0, hi = ts.length - 1; while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (ts[mid] <= t) lo = mid; else hi = mid - 1; } return lo; }
  function tick() {
    if (!rp) return; var now = performance.now(), w = tulip.world();
    if (rp.playing) { rp.t += (now - rp.last) / 1000; if (rp.t >= rp.dur) { rp.t = rp.dur; rp.playing = false; $('rp-play').textContent = 'Play again'; } }
    rp.last = now;
    var abs = rp.e.start + rp.t;
    if (rp.joints.length) { var j = rp.joints[nearest(rp.jt, abs)]; w.setJoints(j.name, j.position); rp.shownJoints = j; }
    if (rp.bodies.length) rp.bodies[nearest(rp.bt, abs)].forEach(function (b) { w.setBody(b[0], b[1], b[2]); });
    // the recorded picture, at most 10 a second
    if (!rp.busy && Math.abs(rp.t - rp.frameAt) > 0.1) {
      rp.busy = true; rp.frameAt = rp.t; var img = rp.img, mine = rp;
      img.onload = function () { mine.busy = false; if (rp !== mine) return; var cv = $('camcv0'); if (cv.width !== img.naturalWidth) { cv.width = img.naturalWidth; cv.height = img.naturalHeight; } cv.getContext('2d').drawImage(img, 0, 0); mine.frames++; };
      img.onerror = function () { mine.busy = false; };
      img.src = rp.base + '/frame?t=' + abs.toFixed(3);
    }
    if (document.activeElement !== $('rp-seek')) $('rp-seek').value = Math.round(rp.t / rp.dur * 1000);
    $('rp-time').textContent = C.fmt(rp.t) + ' / ' + C.fmt(rp.dur);
  }
  function stopReplay(keep) {
    var w = tulip.world(); if (w && rp) { var i = w.hooks.indexOf(tick); if (i >= 0) w.hooks.splice(i, 1); }
    rp = null; tulip.replayState = null; if (keep) return;
    C.replay = null; delete $('app').dataset.replay; C.band(); render(); lock(false);
  }
  function lock(on) { $('say-in').disabled = on; $('say-in').placeholder = on ? 'Replaying a recording' : 'Ask or tell the robot'; $('rec').disabled = on; if (tulip.drawHold) setTimeout(tulip.drawHold, 0); }   // who has the arm: one answer for the page (app.js)
  $('rp-exit').addEventListener('click', function () { stopReplay(); });
  $('rp-play').addEventListener('click', function () { if (!rp) return; if (rp.t >= rp.dur) rp.t = 0; rp.playing = !rp.playing || rp.t === 0; rp.last = performance.now(); $('rp-play').textContent = rp.playing ? 'Pause' : 'Play'; });
  $('rp-seek').addEventListener('input', function () { if (rp) { rp.t = $('rp-seek').value / 1000 * rp.dur; rp.playing = false; $('rp-play').textContent = 'Play'; } });

  /* ───────── LeRobot export of a task's episodes ───────── */
  var exTask = null, exDir = '';
  function lrPath() { $('lr-path').textContent = exDir + '/' + (C.slug($('lr-name').value) || 'dataset') + '/  (LeRobot dataset: video, states, actions, task text)'; }
  function openExport(taskId) {
    var t = taskOf(taskId) || curTask(); exTask = t;
    $('lr-task').textContent = t.name; $('lr-n').textContent = '…'; $('lr-dur').textContent = '…'; $('lr-size').textContent = '…';
    $('lr-name').value = C.slug(C.proj.name) + '-' + C.slug(t.name); $('lr-prog').hidden = true; $('lr-bar').style.width = '0'; $('lr-yes').hidden = false; $('lr-yes').disabled = true; $('lr-st').textContent = ''; $('lrx').hidden = false;
    api.get('projects/' + C.proj.id + '/export?task_id=' + t.id).then(function (p) { exDir = p.dir; $('lr-n').textContent = p.episodes; $('lr-dur').textContent = p.duration.toFixed(1) + ' s'; $('lr-size').textContent = C.mb(p.size); $('lr-yes').disabled = !p.episodes; lrPath(); });
  }
  $('lr-btn').addEventListener('click', function () { if (C.proj) openExport(curTask().id); });
  $('lr-name').addEventListener('input', lrPath);
  $('lr-no').addEventListener('click', function () { $('lrx').hidden = true; });
  $('lr-yes').addEventListener('click', function () {
    $('lr-yes').disabled = true; $('lr-prog').hidden = false; delete $('lr-prog').dataset.failed;
    $('lr-st').innerHTML = '<span class="spin"></span>'; $('lr-st').appendChild(document.createTextNode('Starting'));
    api.post('projects/' + C.proj.id + '/export', { task_id: exTask.id, name: $('lr-name').value }).then(function follow(job) {
      tulip.exportJob = job;
      if (job.state === 'running') { $('lr-st').innerHTML = '<span class="spin"></span>'; $('lr-st').appendChild(document.createTextNode(job.step)); $('lr-bar').style.width = Math.max(5, Math.round(job.done / job.total * 90)) + '%'; return C.wait(700).then(function () { return api.get('jobs/' + job.id); }).then(follow); }
      if (job.state === 'done') {
        $('lr-bar').style.width = '100%'; $('lr-st').textContent = job.step + ' to ' + job.output; $('lr-yes').hidden = true;
        (job.skipped || []).forEach(function (k) { $('lr-st').appendChild(el('div', 'muted', 'Left out: ' + k.episode + ' (' + k.why + ')')); });
        return;
      }
      throw new Error(job.error || 'the export failed');
    }).catch(function (e) { $('lr-prog').dataset.failed = '1'; $('lr-st').textContent = 'Export failed: ' + e.message; $('lr-yes').disabled = false; });
  });

  /* episodes started or ended on the headset (B, Y): DimOS's episode monitor changes state by itself; the page follows it,
     and saves an episode that was ended there under its default name (there is no keyboard in a headset). */
  function follow() {
    // also after a reload in the middle of an episode, and on a second page: the episode monitor is the truth
    if (!C.launched || !C.proj || !tulip.ready || !tulip.mods().episodes || pending) return;
    rpc('episodes', 'get_status').then(function (st) {
      if (st.state === 'recording' && !C.recording) {
        C.recording = { start: st.ts, t0: performance.now() - Math.max(0, Date.now() / 1000 - st.ts) * 1000, name: 'Episode ' + (countFor(curTask().id) + 1), task: curTask(), external: true };
        recUI(true); recTimer = setInterval(function () { if (C.recording) recClock(); }, 250);
      } else if (st.state === 'idle' && C.recording) {   // ended on the headset
        var r = C.recording; endRecording();
        if (st.last_event === 'save' && C.proj.headset && r.external && !r.reloaded) api.post('projects/' + C.proj.id + '/episodes', { task_id: r.task.id, name: r.name, note: 'recorded from the headset', start: r.start, end: st.ts }).then(load).catch(function (e) { C.notify('Recording', 'Could not save the headset episode: ' + e.message); });
        else setTimeout(load, 1500);   // ended on another page, which saves it
      }
    }).catch(function () {});
  }
  setInterval(follow, 1000);

  /* the recorder's session has a ceiling (a setting of the app, 10 GB unless changed). Between episodes the server keeps
     only the last minutes, so the ceiling is what one episode may take: the page says so before the episode gets there,
     and when it does the episode is ended and offered for saving (nothing of it is lost; it just cannot go on). */
  var gb = function (bytes) { return (bytes / 1e9).toFixed(bytes < 1e10 ? 1 : 0) + ' GB'; };
  function watchSession() {
    if (!C.launched || !C.proj || !C.recording) return;
    api.get('session').then(function (s) {
      var e = s.episode, r = C.recording;
      tulip.session = s;
      if (!e || !r || Math.abs(e.start - r.start) > 1.5) return;
      if (e.capped && !pending) {
        C.notify('Recording', 'This episode reached the largest size a session holds (' + gb(s.episode_bytes) + ' of the ' + gb(s.limit_bytes) + ' limit) and was ended there. Save it or discard it.');
        finishRec(e.end);
      } else if (e.warn && !pending && r.warned) {
        if (e.seconds_left != null) r.endsAt = performance.now() + e.seconds_left * 1000;
      } else if (e.warn && !r.warned && !pending) {
        r.warned = true; if (e.seconds_left != null) r.endsAt = performance.now() + e.seconds_left * 1000;
        var left = e.seconds_left == null ? '' : ' in about ' + (e.seconds_left >= 90 ? Math.round(e.seconds_left / 60) + ' minutes' : Math.max(5, Math.round(e.seconds_left / 5) * 5) + ' seconds');
        C.notify('Recording', 'This episode is getting large. A session holds ' + gb(s.limit_bytes) + ': at ' + gb(s.episode_bytes) + left + ' the episode is ended and you are asked to save it. Finish it before then to choose its end yourself.');
      }
    }).catch(function () {});
  }
  setInterval(watchSession, 3000);
  tulip.saveEpisode = save;
  /* The cloud's state changed (cloud.js asks every second while something uploads). Rows whose state is the same are
     left as they are: only the line and the percent of an upload in progress move. Any other change draws the list. */
  /* Everything of the cloud a row shows except an upload's progress: when it is the same, the row stays as it is. */
  function cloudKey(cs, signed) { return [cs.state, cs.waiting || '', cs.error || '', cs.link || '', signed ? 1 : 0].join('|'); }
  function renderCloud() {
    var rowsNow = document.querySelectorAll('#rlist .rrow[data-episode]'), same = rowsNow.length > 0, moving = [];
    Array.prototype.forEach.call(rowsNow, function (row) {
      var e = episodes.filter(function (x) { return x.id === row.dataset.episode; })[0]; if (!e) { same = false; return; }
      var cs = tulip.cloud.of(e.path, e.cloud);
      if (cloudKey(cs, tulip.cloud.signedIn()) !== row.dataset.cloudKey) same = false;
      else if (cs.state === 'uploading') moving.push([row, e, Math.round((cs.progress || 0) * 100)]);
    });
    if (!same) return render();
    moving.forEach(function (m) { m[0].style.setProperty('--p', m[2]); lastPct[m[1].path] = m[2]; var t = m[0].querySelector('.uppct span'); if (t) t.textContent = m[2] + '%'; });
  }
  tulip.renderCloud = renderCloud;
  tulip.renderRecs = render; tulip.loadEpisodes = load; tulip.episodes = function () { return episodes; };
  tulip.onProject = (tulip.onProject || []).concat([function () { if (rp) stopReplay(); if (C.recording) endRecording(); load(); }]);
})();
