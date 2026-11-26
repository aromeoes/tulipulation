/* Tulipulation: the Perception panel.

   One thing: the list of things the project looks for, and whether the detector finds them. Each thing is a row
   that can be tried in place; the row keeps its last result, so the list is also a status of what the detector
   recognises right now. The one field tries a word and, if it is worth keeping, adds it. Results are drawn on the
   camera's picture, in the panel. Above the list is what the camera shows now, in free words, with the things it
   names offered for the list.

   The tries are made by DimOS's scene registration itself, with the tries the app added to it
   (src/tulipulation/perception_tester.py): a try with the project's detector runs on the model that is already in
   memory, changes nothing in the project and leaves nothing in the pick skills' memory. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, rpc = tulip.rpc;
  var KEEP = 5;                       // the last tries stay to compare (under Details)
  var tries = [], shown = null, busy = false, described = null;
  var rows = {};                      // word (lower case) -> its last result: {found, best, ms, detector, job, at, error}
  var loose = null;                   // the last try of a word that is not in the list: {word, r}
  var INK = ['#1B3AFF', '#A26C21', '#22903A', '#F52C54', '#5E5E5E', '#7E9AFF'];   // the brand's state colours, one per word of a try

  function has() { return !!tulip.mods().tester; }
  function words() { return tulip.lookFor(); }
  function low(w) { return String(w).toLowerCase(); }
  function detectorName(id) { var d = tulip.detectors().filter(function (x) { return x.id === id; })[0]; return d ? d.name : id === 'moondream' ? 'Moondream' : id; }
  function secs(ms) { return ms == null ? '' : ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(1) + ' s'; }
  function quoted(list) { return list.map(function (w) { return '"' + w + '"'; }).join(', '); }

  /* ───────── the list: one row per thing, with its last result ───────── */
  function rowSay(st) {
    if (!st) return ['', 'not tried yet'];
    if (st.error) return ['error', 'the try did not run'];
    if (!st.found) return ['none', 'not found'];
    return ['found', (st.found === 1 ? 'found' : st.found + ' found') + (st.best == null ? '' : ' · ' + st.best.toFixed(2))];
  }
  function renderList() {
    var host = $('perc-list'), list = words(), real = !!tulip.real;
    host.textContent = '';
    list.forEach(function (w, i) {
      var st = rows[low(w)], say = rowSay(st);
      var r = el('div', 'prw'); r.dataset.word = w; r.dataset.state = say[0]; r.draggable = true; r.tabIndex = 0; r.setAttribute('role', 'listitem');
      r.setAttribute('aria-label', w + ': ' + say[1] + '. ' + (i + 1) + ' of ' + list.length + '. Arrow up and down change the order.');
      var dot = el('i', 'pdot'); dot.setAttribute('aria-hidden', 'true'); r.appendChild(dot);
      // the name, and under it the grasp taught for it from the arm's pose, when there is one (taught_grasp.py)
      var taught = C.proj && C.proj.taught_grasps && C.proj.taught_grasps[low(w)], nm = el('span', 'pnm'); nm.appendChild(el('b', '', w));
      if (taught) { var tl = el('small', 'ptaught', 'taught grasp: ' + Math.round(taught.tilt_deg) + '°, from the ' + (taught.from || 'arm')); tl.title = 'Taught ' + (taught.taught_at ? new Date(taught.taught_at * 1000).toLocaleString() : '') + ': ' + Math.round(taught.tilt_deg) + '° from vertical, ' + Math.abs(Math.round(taught.heading_deg)) + '° ' + (taught.heading_deg > 0 ? 'left' : 'right') + ' of the line from the arm\'s base, roll ' + Math.round(taught.roll_deg) + '°. pick_object tries it first.'; nm.appendChild(tl); }
      r.appendChild(nm);
      var res = el('span', 'pres', say[1] + (st && !st.error && st.ms != null ? ' · ' + secs(st.ms) : '')); if (st && st.error) res.title = st.error; r.appendChild(res);
      var t = el('button', 'btn pmini', 'Try'); t.type = 'button'; t.dataset.act = 'try'; t.setAttribute('aria-label', 'Try ' + w); t.disabled = busy || !has();
      t.addEventListener('click', function (e) { e.stopPropagation(); tryWords([w]); }); r.appendChild(t);
      var teachable = !!tulip.mods().teach;
      if (teachable) {
        r.classList.add('t6');
        var g = el('button', 'btn pmini', 'Teach'); g.type = 'button'; g.dataset.act = 'teach'; g.title = 'Teach grasp from the arm\'s pose: put the fingers around the ' + w + ' (jog or Planner), then press. It must be in the latest scan.'; g.setAttribute('aria-label', 'Teach grasp for ' + w + ' from the arm\'s pose');
        g.disabled = busy || C.blocked();
        g.addEventListener('click', function (e) { e.stopPropagation(); teach(w, g); }); r.appendChild(g);
      }
      var x = el('button', 'ib'); x.type = 'button'; x.dataset.act = 'remove'; x.setAttribute('aria-label', 'Remove ' + w + ' from the list'); x.title = 'Remove from the list'; x.innerHTML = '<svg viewBox="0 0 10 10"><path d="M2 2l6 6M8 2l-6 6"/></svg>';
      x.addEventListener('click', function (e) { e.stopPropagation(); save(list.filter(function (_, k) { return k !== i; })); }); r.appendChild(x);
      // its last result is shown again on the picture when the row is pressed
      r.addEventListener('click', function () { var last = st && tries.filter(function (q) { return q.job === st.job; })[0]; if (last) show(last); });
      r.addEventListener('keydown', function (e) {
        if (e.target !== r) return;
        if (e.key === 'Enter') { e.preventDefault(); tryWords([w]); return; }
        var to = e.key === 'ArrowUp' ? i - 1 : e.key === 'ArrowDown' ? i + 1 : -1;
        if (to < 0 || to >= list.length) return; e.preventDefault(); move(list, i, to, w);
      });
      r.addEventListener('dragstart', function (e) { e.dataTransfer.setData('text/plain', String(i)); e.dataTransfer.effectAllowed = 'move'; r.classList.add('drag'); });
      r.addEventListener('dragend', function () { r.classList.remove('drag'); });
      r.addEventListener('dragover', function (e) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; });
      r.addEventListener('drop', function (e) { e.preventDefault(); var from = parseInt(e.dataTransfer.getData('text/plain'), 10); if (!isNaN(from) && from !== i) move(list, from, i, list[from]); });
      host.appendChild(r);
    });
    // an empty list asks what is on the bench; a simulated one can take back the bench's own words
    var empty = $('perc-empty'); empty.hidden = list.length > 0;
    if (!list.length) empty.textContent = real
      ? 'Nothing to look for yet. What is on your bench? Type a thing above and try it, or press Describe: the things the camera names can be added with one press.'
      : 'Nothing to look for. Type a thing above and try it.';
    var back = $('perc-back'), scene = tulip.sceneThings();
    var missing = !real && scene ? scene.words.filter(function (w) { return list.map(low).indexOf(low(w)) < 0; }) : [];
    back.hidden = !missing.length; back.textContent = missing.length ? 'Put back the bench’s own: ' + missing.join(', ') : '';
    back.onclick = function () { save(list.concat(missing)); };
    $('perc-all').hidden = list.length < 2; $('perc-all').disabled = busy || !has();
    var known = $('perc-known'); known.textContent = ''; list.forEach(function (w) { var o = document.createElement('option'); o.value = w; known.appendChild(o); });
    var found = list.filter(function (w) { return rows[low(w)] && rows[low(w)].found; }).length, tried = list.filter(function (w) { return rows[low(w)] && !rows[low(w)].error; }).length;
    $('perc-sub').textContent = !list.length ? 'nothing to look for yet' : list.length + (list.length === 1 ? ' thing' : ' things') + (tried ? ' · ' + found + ' of ' + tried + ' tried found' : '');
    renderLoose();
  }
  function move(list, from, to, word) {
    var next = list.slice(); next.splice(to, 0, next.splice(from, 1)[0]);
    save(next).then(function () { var r = $('perc-list').querySelector('[data-word="' + (window.CSS && CSS.escape ? CSS.escape(word) : word) + '"]'); if (r) r.focus(); });
  }
  function addWord(w) { var list = words(); if (list.map(low).indexOf(low(w)) >= 0 || list.length >= 12) return Promise.resolve(); return save(list.concat([w])); }
  function save(list) {
    return tulip.setLookFor(list).then(function () {
      $('perc-saved').textContent = tulip.mods().agent ? 'Saved. The agent is told with your next message; nothing restarts.' : 'Saved. Nothing restarts.';
      clearTimeout(save.t); save.t = setTimeout(function () { $('perc-saved').textContent = ''; }, 4000);
    });
  }
  /* a word that was tried and is not in the list: what came of it, and the way to keep it */
  function renderLoose() {
    var host = $('perc-loose'), inList = loose && words().map(low).indexOf(low(loose.word)) >= 0;
    host.hidden = !loose || inList; host.textContent = '';
    if (!loose || inList) return;
    var say = rowSay(loose.st);
    host.dataset.state = say[0];
    var dot = el('i', 'pdot'); dot.setAttribute('aria-hidden', 'true'); host.appendChild(dot);
    host.appendChild(el('b', '', loose.word)); host.appendChild(el('span', 'pres', say[1] + (loose.st.ms != null && !loose.st.error ? ' · ' + secs(loose.st.ms) : '')));
    var add = el('button', 'btn pmini', 'Add to list'); add.type = 'button'; add.id = 'perc-keep'; add.disabled = words().length >= 12;
    add.addEventListener('click', function () { var w = loose.word; rows[low(w)] = loose.st; addWord(w).then(function () { $('perc-word').value = ''; }); });
    host.appendChild(add);
  }

  /* ───────── a try ───────── */
  function job(start) {
    // the module answers a job number at once; the answer is asked for until it is there (a first load takes a while)
    return start.then(function (began) {
      if (!began || began.error) throw new Error((began && began.error) || 'the try did not start');
      return new Promise(function (resolve, reject) {
        (function ask() {
          rpc('tester', 'tried', [began.job]).then(function (r) {
            if (!r.done) { $('perc-step').textContent = (r.step || 'Working') + '…'; setTimeout(ask, 300); return; }
            resolve(r);
          }).catch(reject);
        })();
      });
    });
  }
  function state(on, say) {
    busy = on; $('perc-go').disabled = on || !has(); $('perc-describe').disabled = on || !has(); $('perc-all').disabled = on || !has(); $('perc-step').textContent = on ? (say || 'Working') + '…' : '';
    Array.prototype.forEach.call(document.querySelectorAll('#perc-list [data-act=try]'), function (b) { b.disabled = on || !has(); });
  }
  function options() { return { detector: $('perc-det').value, threshold: $('perc-thr').value, segmenter: $('perc-seg').value }; }
  function tryWords(list, opts) {
    if (busy || !has() || !list.length) return Promise.resolve(null);
    opts = opts || options();
    state(true, 'Looking');
    var kw = { detector: opts.detector || '', segmenter: opts.segmenter || '' };
    if (opts.threshold != null && opts.threshold !== '') kw.threshold = Number(opts.threshold);
    return job(rpc('tester', 'try_words', [list], kw)).then(function (r) {
      state(false); r.at = Date.now(); r.words = r.words || list;
      note(list, r);
      tries.unshift(r); tries = tries.slice(0, KEEP); show(r); renderTries(); renderList(); return r;
    }).catch(function (e) { state(false); var r = { words: list, error: e.message, found: [], at: Date.now() }; note(list, r); show(r); renderList(); return null; });
  }
  /* what a try says about each of its words: on the row of a listed word, or beside the field for another */
  function note(list, r) {
    var inList = words().map(low);
    list.forEach(function (w) {
      var mine = (r.found || []).filter(function (f) { return low(f.word) === low(w); });
      var st = { found: mine.length, best: r.fixed_confidence || !mine.length ? null : Math.max.apply(null, mine.map(function (f) { return f.confidence; })), ms: r.total_ms, detector: r.detector, job: r.job, at: r.at, error: r.error || null };
      if (inList.indexOf(low(w)) >= 0) rows[low(w)] = st; else loose = { word: w, st: st };
    });
  }

  /* what a try used, in one line: the detector, its threshold, the masks, and how long each step took */
  function used(r) {
    var parts = [detectorName(r.detector) + (r.fixed_confidence ? ' (gives no score)' : r.threshold != null ? ' at ' + r.threshold : '')];
    parts.push(r.segmenter && r.segmenter !== 'none' ? 'masks by ' + r.segmenter : 'no masks');
    var steps = [];
    if (r.load_ms > 50) steps.push('loading ' + secs(r.load_ms)); if (r.detect_ms != null) steps.push('detector ' + secs(r.detect_ms)); if (r.segment_ms != null) steps.push('masks ' + secs(r.segment_ms));
    return parts.join(' · ') + ' · ' + secs(r.total_ms) + (steps.length ? ' (' + steps.join(', ') + ')' : '') + (r.shared && r.shared.detector === 'project' ? ' · the project’s own model' : '');
  }
  function summary(r) {
    if (r.error) return r.error;
    if (r.nothing) return 'Nothing found for ' + quoted(r.words) + '.';
    var by = {}; r.found.forEach(function (f) { by[f.word] = (by[f.word] || 0) + 1; });
    var miss = r.words.filter(function (w) { return !by[w]; });
    return 'Found ' + Object.keys(by).map(function (w) { return by[w] + ' × ' + w; }).join(', ') + (miss.length ? '. Nothing for ' + quoted(miss) : '') + '.';
  }
  function show(r) {
    shown = r;
    $('perc-res').hidden = false; $('perc-say').textContent = summary(r); $('perc-say').dataset.kind = r.error ? 'error' : r.nothing ? 'none' : 'found';
    $('perc-used').textContent = r.error ? '' : used(r);
    // who answered: the perception module and the models this try ran, as the module names them
    $('perc-by').hidden = !r.by; $('perc-by').textContent = ''; if (r.by) $('perc-by').appendChild(tulip.byLabel(r.by, 'detection'));
    // a try that could not load another model is not a dead end: the project's own detector is one press away
    $('perc-instead').hidden = r.instead !== 'project';
    $('perc-instead').onclick = function () { $('perc-det').value = ''; thresholdHint(); tryWords(r.words, { detector: '', threshold: '', segmenter: '' }); };
    var list = $('perc-found'); list.textContent = '';
    (r.found || []).forEach(function (f) {
      var li = el('li', ''), dot = el('i', ''); dot.style.background = colour(r, f.word); li.appendChild(dot);
      li.appendChild(el('b', '', f.word));
      li.appendChild(el('span', '', r.fixed_confidence ? 'no score' : 'confidence ' + f.confidence.toFixed(2)));
      li.appendChild(el('span', '', f.position ? 'at x ' + f.position[0].toFixed(3) + ', y ' + f.position[1].toFixed(3) + ', z ' + f.position[2].toFixed(3) + ' m (' + r.position_frame + ')'
        : f.in_camera ? f.in_camera[2].toFixed(2) + ' m from the camera' : 'no depth there'));
      list.appendChild(li);
    });
    draw(r);
  }
  function colour(r, word) { var i = r.words.map(low).indexOf(low(word)); return INK[(i < 0 ? 0 : i) % INK.length]; }
  function draw(r) {
    var cv = $('perc-cv'), pic = r.picture || {};
    $('perc-cvbox').hidden = !pic.jpeg;
    if (!pic.jpeg) return;
    var img = new Image();
    img.onload = function () {
      if (shown !== r) return;
      var w = pic.width || img.naturalWidth, h = pic.height || img.naturalHeight;
      cv.width = w; cv.height = h; cv.style.aspectRatio = w + ' / ' + h;
      var g = cv.getContext('2d'); g.drawImage(img, 0, 0, w, h);
      var px = Math.max(1, w / 520);   // lines and letters keep their size on a large picture
      (r.found || []).forEach(function (f) {
        var c = colour(r, f.word);
        (f.outline || []).forEach(function (poly) {
          if (poly.length < 3) return; g.beginPath(); poly.forEach(function (p, k) { if (k) g.lineTo(p[0], p[1]); else g.moveTo(p[0], p[1]); }); g.closePath();
          g.globalAlpha = 0.28; g.fillStyle = c; g.fill(); g.globalAlpha = 1; g.lineWidth = 1.5 * px; g.strokeStyle = c; g.stroke();
        });
        var b = f.box; g.lineWidth = 2 * px; g.strokeStyle = c; g.strokeRect(b[0], b[1], b[2] - b[0], b[3] - b[1]);
        var label = f.word + (r.fixed_confidence ? '' : ' ' + f.confidence.toFixed(2)); g.font = '600 ' + Math.round(12 * px) + 'px Switzer, Inter, sans-serif';
        var tw = g.measureText(label).width + 8 * px, th = 16 * px, ty = b[1] - th < 0 ? b[1] : b[1] - th;
        g.fillStyle = c; g.fillRect(b[0] - px, ty, tw, th); g.fillStyle = '#FFFFFF'; g.textBaseline = 'middle'; g.fillText(label, b[0] + 3 * px, ty + th / 2);
      });
      cv.dataset.drawn = String(r.job); cv.dataset.boxes = String((r.found || []).length);
    };
    img.src = pic.jpeg;
  }
  function renderTries() {
    var host = $('perc-tries'); host.textContent = '';
    $('perc-tries-h').hidden = !tries.length;
    tries.forEach(function (r) {
      var b = el('button', 'ptry'); b.type = 'button'; b.setAttribute('aria-pressed', String(r === shown));
      b.appendChild(el('b', '', r.words.join(', ')));
      b.appendChild(el('span', '', r.error ? 'did not run' : detectorName(r.detector) + (r.fixed_confidence || r.threshold == null ? '' : ' at ' + r.threshold) + ' · ' + (r.nothing ? 'nothing' : r.found.length + ' found') + ' · ' + secs(r.total_ms)));
      b.addEventListener('click', function () { show(r); renderTries(); });
      host.appendChild(b);
    });
  }

  // the one field: Enter (or Try) tries the word; a word worth keeping is then added from its result
  $('perc-try').addEventListener('submit', function (e) {
    e.preventDefault();
    var w = $('perc-word').value.replace(/\s+/g, ' ').trim();
    if (!w) { $('perc-word').focus(); return; }
    tryWords([w]);
  });
  $('perc-all').addEventListener('click', function () { tryWords(words()); });
  function tryOptions() {
    var det = $('perc-det'), now = det.value, mine = (C.proj && C.proj.perception && C.proj.perception.detector) || '';
    var runs = tulip.real && mine === 'owlv2' ? 'moondream' : mine;   // on real hardware a project on the default detector runs DimOS's default for it
    det.textContent = '';
    var o = document.createElement('option'); o.value = ''; o.textContent = "the project's (" + detectorName(runs) + ', in memory)'; det.appendChild(o);
    tulip.detectors().forEach(function (d) { var x = document.createElement('option'); x.value = d.id; x.textContent = d.name; det.appendChild(x); });
    det.value = now; det.dataset.runs = runs; thresholdHint();
    $('perc-det-now').textContent = 'This project looks with ' + detectorName(runs) + '. Changing it restarts the project (DimOS loads the detector when it starts).';
  }
  function thresholdHint() {
    var d = $('perc-det').value || $('perc-det').dataset.runs || '';
    var none = d === 'moondream';   // Moondream gives no score to set a threshold on
    $('perc-thr').disabled = none; $('perc-thr').placeholder = none ? 'no score' : "the detector's own"; if (none) $('perc-thr').value = '';
  }
  $('perc-det').addEventListener('change', thresholdHint);
  $('perc-det-change').addEventListener('click', function () { tulip.openSettings(); });

  /* ───────── what the camera shows now: a free description, and its things offered for the list ───────── */
  function describe() {
    if (busy || !has()) return Promise.resolve(null);
    var how = $('perc-how').value;
    $('perc-desc').dataset.kind = ''; $('perc-desc-by').textContent = 'asking…';
    state(true, 'Describing the picture');
    return job(rpc('tester', 'describe', [], { how: how })).then(function (r) {
      state(false); described = r;
      if (r.error) { $('perc-desc').dataset.kind = 'error'; $('perc-desc-lab').textContent = 'The camera shows'; $('perc-desc-by').textContent = 'no description'; $('perc-desc-txt').textContent = r.error; offers([]); return r; }
      // who answered: the model that described the picture in this very answer, as the module names it
      $('perc-desc-lab').textContent = ''; $('perc-desc-lab').appendChild(tulip.byLabel(r.by, 'description')); $('perc-desc-lab').title = r.model || '';
      $('perc-desc-by').textContent = (r.how ? r.how + ' · ' : '') + secs(r.describe_ms);
      $('perc-desc-txt').textContent = r.answer || 'It gave no description.';
      offers(r.offers || []);
      return r;
    }).catch(function (e) { state(false); $('perc-desc').dataset.kind = 'error'; $('perc-desc-by').textContent = 'no description'; $('perc-desc-txt').textContent = e.message; return null; });
  }
  function offers(list) {
    var host = $('perc-offers'), have = words().map(low); host.textContent = '';
    list.filter(function (w) { return have.indexOf(low(w)) < 0; }).forEach(function (w) {
      var b = el('button', 'chip add', '+ ' + w); b.type = 'button'; b.title = 'Add "' + w + '" to the things to look for';
      b.addEventListener('click', function () { b.disabled = true; addWord(w).then(function () { b.remove(); }); });
      host.appendChild(b);
    });
  }
  $('perc-describe').addEventListener('click', describe);
  $('perc-how').addEventListener('change', function () {
    if (!C.proj) return; C.proj.perception.describe_with = $('perc-how').value;
    C.saveProject({ perception: { describe_with: $('perc-how').value } });   // asked for with each call: nothing restarts
  });
  /* "What do you see?" asked of both: the description, then the whole list tried */
  function askBoth() { return describe().then(function () { var list = words(); return list.length ? tryWords(list, { detector: '', threshold: '', segmenter: '' }) : null; }); }

  /* ───────── with the project ───────── */
  function onProject() {
    tries = []; shown = null; described = null; busy = false; rows = {}; loose = null;
    $('perc-res').hidden = true; $('perc-step').textContent = ''; $('perc-word').value = ''; $('perc-tries').textContent = ''; $('perc-tries-h').hidden = true;
    $('perc-desc-txt').textContent = ''; $('perc-desc-by').textContent = ''; $('perc-desc-lab').textContent = 'The camera shows'; $('perc-by').hidden = true; $('perc-offers').textContent = ''; $('perc-desc').dataset.kind = '';
    $('perc-how').value = (C.proj && C.proj.perception && C.proj.perception.describe_with) || 'auto';
    onReady(); renderList();
  }
  function onReady() {
    var cams = C.proj && C.proj.cameras && C.proj.cameras.length, on = has() && !!cams;
    $('perc-off').hidden = on; $('perc-on').hidden = !on;
    if (!on) $('perc-off').textContent = !cams ? 'This project has no camera: there is nothing to look with.' : 'This run has no scene registration to try words with. Restart the project to get it.';
    $('perc-go').disabled = !on || busy; $('perc-describe').disabled = !on || busy;
    $('perc-desc-txt').dataset.empty = tulip.real ? 'Press Describe: the camera says what is on your bench, and the things it names can go on the list.' : 'Press Describe for what the camera shows, in free words.';
    tryOptions();
  }
  tulip.onProject = (tulip.onProject || []).concat([onProject]);
  tulip.onLookFor = (tulip.onLookFor || []).concat([function () { if (C.proj) { onReady(); renderList(); } }]);
  /* Teach a grasp for a thing from the arm's pose now (taught_grasp.TaughtGrasps.teach_now): stored with the project,
     relative to the thing; pick_object tries it first. */
  function teach(w, button) {
    button.disabled = true; button.textContent = 'Teaching…';
    rpc('teach', 'teach_now', [w]).then(function (made) {
      if (!made.ok) { C.notify('Teach grasp', made.why); return; }
      if (C.proj) { C.proj.taught_grasps = C.proj.taught_grasps || {}; C.proj.taught_grasps[made.thing] = made.taught; }
    }).catch(function (e) { C.notify('Teach grasp', 'It did not run: ' + e.message); }).then(function () { renderList(); });
  }
  tulip.perception = { tries: function () { return tries; }, shown: function () { return shown; }, rows: function () { return rows; }, described: function () { return described; }, tryWords: tryWords, describe: describe, askBoth: askBoth, busy: function () { return busy; }, render: renderList };
})();
