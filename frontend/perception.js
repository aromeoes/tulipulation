/* Tulipulation: the Perception panel.

   What the project looks for, and a tester to find out whether it is found: type a word, run a detector on the
   camera's picture as it is now, and see the answer drawn on that very picture. The tries are made by the app's
   own tester module (src/tulipulation/perception_tester.py), which runs DimOS's detectors by itself: a try changes
   nothing in the project and leaves nothing in the pick skills' memory.

   "What do you see?" is answered two ways, side by side: a free description of the picture from a vision-language
   model (it needs no list, and offers words for the list), and what the detector finds of the list. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, rpc = tulip.rpc;
  var KEEP = 5;                       // the last tries stay to compare
  var tries = [], shown = null, busy = false, lastAsk = null;
  var INK = ['#1B3AFF', '#A26C21', '#22903A', '#F52C54', '#5E5E5E', '#7E9AFF'];   // the brand's state colours, one per word of a try

  function has() { return !!tulip.mods().tester; }
  function words() { return tulip.lookFor(); }
  function detectorName(id) { var d = tulip.detectors().filter(function (x) { return x.id === id; })[0]; return d ? d.name : id; }
  function secs(ms) { return ms == null ? '' : ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(1) + ' s'; }

  /* ───────── the list ───────── */
  function renderList() {
    var host = $('perc-words'), list = words(), real = !!tulip.real;
    host.textContent = '';
    list.forEach(function (w, i) {
      var c = el('span', 'chip', w); c.draggable = true; c.dataset.word = w; c.tabIndex = 0; c.title = 'Drag, or use the arrow keys, to change the order';
      c.setAttribute('role', 'listitem'); c.setAttribute('aria-label', w + ', ' + (i + 1) + ' of ' + list.length);
      var x = el('button', ''); x.type = 'button'; x.setAttribute('aria-label', 'Remove ' + w); x.innerHTML = '<svg viewBox="0 0 10 10"><path d="M2 2l6 6M8 2l-6 6"/></svg>';
      x.addEventListener('click', function () { save(list.filter(function (_, k) { return k !== i; })); });
      c.appendChild(x);
      c.addEventListener('keydown', function (e) {
        var to = e.key === 'ArrowLeft' ? i - 1 : e.key === 'ArrowRight' ? i + 1 : -1;
        if (to < 0 || to >= list.length) return; e.preventDefault(); move(list, i, to, w);
      });
      c.addEventListener('dragstart', function (e) { e.dataTransfer.setData('text/plain', String(i)); e.dataTransfer.effectAllowed = 'move'; c.classList.add('drag'); });
      c.addEventListener('dragend', function () { c.classList.remove('drag'); });
      c.addEventListener('dragover', function (e) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; });
      c.addEventListener('drop', function (e) { e.preventDefault(); var from = parseInt(e.dataTransfer.getData('text/plain'), 10); if (!isNaN(from) && from !== i) move(list, from, i, list[from]); });
      host.appendChild(c);
    });
    var add = document.createElement('input'); add.type = 'text'; add.id = 'perc-add'; add.placeholder = list.length ? 'Add a thing, then Enter' : 'Name a thing, then Enter'; add.maxLength = 40;
    add.setAttribute('aria-label', 'Add a thing to look for'); add.autocomplete = 'off'; add.disabled = list.length >= 12;
    function take() { var w = add.value.replace(/\s+/g, ' ').trim(); if (!w) return; add.value = ''; addWord(w); }
    add.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); take(); } });
    host.appendChild(add);
    // where the list comes from, said in one line; an empty list asks what is on the bench
    $('perc-list-say').textContent = real ? 'what you said is on your bench' : 'from what is on the simulated bench, with your changes';
    var empty = $('perc-empty'); empty.hidden = list.length > 0;
    if (!list.length) empty.textContent = real
      ? 'What is on your bench? Name the things above, one at a time. Or press "Ask both" below: the description offers words to add with one click.'
      : 'Nothing to look for. Name a thing above, or put back the words of the things on the bench.';
    var back = $('perc-back'), scene = tulip.sceneThings();
    var missing = !real && scene ? scene.words.filter(function (w) { return list.map(low).indexOf(low(w)) < 0; }) : [];
    back.hidden = !missing.length; back.textContent = missing.length ? 'Put back: ' + missing.join(', ') : '';
    back.onclick = function () { save(list.concat(missing)); };
    var known = $('perc-known'); known.textContent = ''; list.forEach(function (w) { var o = document.createElement('option'); o.value = w; known.appendChild(o); });
    $('perc-sub').textContent = list.length ? list.length + (list.length === 1 ? ' thing' : ' things') : 'nothing to look for yet';
  }
  function low(w) { return w.toLowerCase(); }
  function move(list, from, to, word) {
    var next = list.slice(); next.splice(to, 0, next.splice(from, 1)[0]);
    save(next).then(function () { var c = $('perc-words').querySelector('[data-word="' + (window.CSS && CSS.escape ? CSS.escape(word) : word) + '"]'); if (c) c.focus(); });
  }
  function addWord(w) { var list = words(); if (list.map(low).indexOf(low(w)) >= 0 || list.length >= 12) return Promise.resolve(); return save(list.concat([w])); }
  function save(list) {
    return tulip.setLookFor(list).then(function () {
      $('perc-saved').textContent = tulip.mods().agent ? 'Saved. The agent is told with your next message; nothing restarts.' : 'Saved. Nothing restarts.';
      clearTimeout(save.t); save.t = setTimeout(function () { $('perc-saved').textContent = ''; }, 4000);
    });
  }

  /* ───────── a try ───────── */
  function job(start) {
    // the tester answers a job number at once; the answer is asked for until it is there (a first load takes a while)
    return start.then(function (began) {
      if (!began || began.error) throw new Error((began && began.error) || 'the tester did not start');
      return new Promise(function (resolve, reject) {
        (function ask() {
          rpc('tester', 'tried', [began.job]).then(function (r) {
            if (!r.done) { $('perc-step').textContent = (r.step || 'Working') + '…'; setTimeout(ask, 400); return; }
            if (r.error) reject(new Error(r.error)); else resolve(r);
          }).catch(reject);
        })();
      });
    });
  }
  function state(on, say) { busy = on; $('perc-go').disabled = on; $('perc-ask').disabled = on; $('perc-step').textContent = on ? (say || 'Working') + '…' : ''; }
  function tryWords(list, opts) {
    if (busy || !has()) return Promise.resolve(null);
    opts = opts || {};
    state(true, 'Starting');
    var kw = { detector: opts.detector || '', segmenter: opts.segmenter || '' };
    if (opts.threshold != null && opts.threshold !== '') kw.threshold = Number(opts.threshold);
    return job(rpc('tester', 'try_words', [list], kw)).then(function (r) {
      state(false); r.at = Date.now(); r.asked = { detector: kw.detector, threshold: kw.threshold, segmenter: kw.segmenter };
      tries.unshift(r); tries = tries.slice(0, KEEP); show(r); renderTries(); return r;
    }).catch(function (e) { state(false); fail(e.message); return null; });
  }
  function fail(what) { $('perc-res').hidden = false; $('perc-cvbox').hidden = true; $('perc-found').textContent = ''; $('perc-say').textContent = 'The try did not run: ' + what; $('perc-say').dataset.kind = 'error'; }

  /* what a try used, in one line: the detector, its threshold, the masks, and how long each step took */
  function used(r) {
    var parts = [detectorName(r.detector) + (r.fixed_confidence ? ' (gives no score)' : r.threshold != null ? ' at ' + r.threshold : '')];
    parts.push(r.segmenter && r.segmenter !== 'none' ? 'masks by ' + r.segmenter : 'no masks');
    var t = [secs(r.total_ms)]; var steps = [];
    if (r.load_ms > 50) steps.push('loading ' + secs(r.load_ms)); if (r.detect_ms != null) steps.push('detector ' + secs(r.detect_ms)); if (r.segment_ms != null) steps.push('masks ' + secs(r.segment_ms));
    return parts.join(' · ') + ' · ' + t[0] + (steps.length ? ' (' + steps.join(', ') + ')' : '');
  }
  function summary(r) {
    if (r.nothing) return 'Nothing found for ' + r.words.map(function (w) { return '"' + w + '"'; }).join(', ') + '.';
    var by = {}; r.found.forEach(function (f) { by[f.word] = (by[f.word] || 0) + 1; });
    var miss = r.words.filter(function (w) { return !by[w]; });
    return Object.keys(by).map(function (w) { return by[w] + ' × ' + w; }).join(', ') + (miss.length ? '. Nothing for ' + miss.map(function (w) { return '"' + w + '"'; }).join(', ') : '') + '.';
  }
  function show(r) {
    shown = r;
    $('perc-res').hidden = false; $('perc-cvbox').hidden = false; delete $('perc-say').dataset.kind;
    $('perc-say').textContent = summary(r); $('perc-used').textContent = used(r);
    var list = $('perc-found'); list.textContent = '';
    r.found.forEach(function (f, i) {
      var li = el('li', ''), dot = el('i', ''); dot.style.background = colour(r, f.word); li.appendChild(dot);
      li.appendChild(el('b', '', f.word));
      li.appendChild(el('span', '', r.fixed_confidence ? 'no score' : 'confidence ' + f.confidence.toFixed(2)));
      li.appendChild(el('span', '', f.position ? 'at x ' + f.position[0].toFixed(3) + ', y ' + f.position[1].toFixed(3) + ', z ' + f.position[2].toFixed(3) + ' m (' + r.position_frame + ')'
        : f.in_camera ? f.in_camera[2].toFixed(2) + ' m from the camera (its place on the arm is not known: no position)' : 'no depth there: no position'));
      li.dataset.n = String(i); list.appendChild(li);
    });
    draw(r);
  }
  function colour(r, word) { var i = r.words.indexOf(word); return INK[(i < 0 ? 0 : i) % INK.length]; }
  function draw(r) {
    var cv = $('perc-cv'), pic = r.picture || {};
    if (!pic.jpeg) { $('perc-cvbox').hidden = true; return; }
    var img = new Image();
    img.onload = function () {
      if (shown !== r) return;
      var w = pic.width || img.naturalWidth, h = pic.height || img.naturalHeight;
      cv.width = w; cv.height = h; cv.style.aspectRatio = w + ' / ' + h;
      var g = cv.getContext('2d'); g.drawImage(img, 0, 0, w, h);
      var px = Math.max(1, w / 640);   // lines and letters keep their size on a large picture
      r.found.forEach(function (f) {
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
      cv.dataset.drawn = String(r.job); cv.dataset.boxes = String(r.found.length);
    };
    img.src = pic.jpeg;
  }
  function renderTries() {
    var host = $('perc-tries'); host.textContent = ''; host.hidden = tries.length < 2;
    tries.forEach(function (r) {
      var b = el('button', 'ptry'); b.type = 'button'; b.setAttribute('aria-pressed', String(r === shown));
      b.appendChild(el('b', '', r.words.join(', ')));
      b.appendChild(el('span', '', detectorName(r.detector) + (r.fixed_confidence || r.threshold == null ? '' : ' at ' + r.threshold) + ' · ' + (r.nothing ? 'nothing' : r.found.length + ' found') + ' · ' + secs(r.total_ms)));
      b.addEventListener('click', function () { show(r); renderTries(); });
      host.appendChild(b);
    });
  }

  $('perc-try').addEventListener('submit', function (e) {
    e.preventDefault();
    var w = $('perc-word').value.replace(/\s+/g, ' ').trim();
    if (!w) { $('perc-word').focus(); return; }
    tryWords([w], { detector: $('perc-det').value, threshold: $('perc-thr').value, segmenter: $('perc-seg').value });
  });
  function tryOptions() {
    var det = $('perc-det'), now = det.value, mine = (C.proj && C.proj.perception && C.proj.perception.detector) || '';
    det.textContent = '';
    var o = document.createElement('option'); o.value = ''; o.textContent = "the project's (" + detectorName(mine) + ')'; det.appendChild(o);
    tulip.detectors().forEach(function (d) { var x = document.createElement('option'); x.value = d.id; x.textContent = d.name; det.appendChild(x); });
    det.value = now; thresholdHint();
    $('perc-det-now').textContent = detectorName(mine) + ' is what this project looks with. Changing it restarts the project (DimOS loads the detector when it starts).';
  }
  function thresholdHint() {
    var d = $('perc-det').value || (C.proj && C.proj.perception && C.proj.perception.detector) || '';
    var none = d === 'moondream' || (!$('perc-det').value && tulip.real && d === 'owlv2');   // moondream gives no score to set a threshold on
    $('perc-thr').disabled = none; $('perc-thr').placeholder = none ? 'no score' : "the detector's own"; if (none) $('perc-thr').value = '';
  }
  $('perc-det').addEventListener('change', thresholdHint);
  $('perc-det-change').addEventListener('click', function () { tulip.openSettings(); });

  /* ───────── "What do you see?": two answers ───────── */
  function askBoth() {
    if (busy || !has()) return;
    var list = words(), how = $('perc-how').value;
    $('perc-two').hidden = false;
    $('perc-a-txt').textContent = ''; $('perc-a-by').textContent = 'asking…'; $('perc-offers').textContent = ''; delete $('perc-a').dataset.kind;
    $('perc-b-txt').textContent = ''; $('perc-b-by').textContent = list.length ? 'waiting for the description…' : ''; delete $('perc-b').dataset.kind;
    state(true, 'Describing the picture');
    lastAsk = { at: Date.now() };
    job(rpc('tester', 'describe', [], { how: how })).then(function (r) {
      lastAsk.described = r;
      $('perc-a-by').textContent = 'by ' + r.by + ' · ' + secs(r.describe_ms) + (r.who === 'openai' && how === 'auto' ? ' · the local model cannot run here' : '');
      $('perc-a-txt').textContent = r.answer || 'It gave no description.';
      offers(r.offers || []);
    }).catch(function (e) {
      $('perc-a').dataset.kind = 'error'; $('perc-a-by').textContent = 'no description'; $('perc-a-txt').textContent = e.message;
    }).then(function () {
      state(false);
      if (!list.length) { $('perc-b-by').textContent = 'nothing to look for'; $('perc-b-txt').textContent = 'The list is empty, so the detector has nothing to find. Add words above' + ($('perc-offers').children.length ? ', or take them from the description.' : '.'); return null; }
      $('perc-b-by').textContent = 'looking…';
      return tryWords(list, {}).then(function (r) {
        if (!r) { $('perc-b').dataset.kind = 'error'; $('perc-b-by').textContent = 'the detector did not run'; $('perc-b-txt').textContent = $('perc-say').textContent; return; }
        lastAsk.detected = r;
        $('perc-b-by').textContent = 'by ' + used(r); $('perc-b-txt').textContent = summary(r) + ' It is drawn on the picture above.';
      });
    });
  }
  function offers(list) {
    var host = $('perc-offers'), have = words().map(low); host.textContent = '';
    list.filter(function (w) { return have.indexOf(low(w)) < 0; }).forEach(function (w) {
      var b = el('button', 'chip add', '+ ' + w); b.type = 'button'; b.title = 'Add "' + w + '" to the things to look for';
      b.addEventListener('click', function () { b.disabled = true; addWord(w).then(function () { b.remove(); }); });
      host.appendChild(b);
    });
    $('perc-offers-say').hidden = !host.children.length;
  }
  $('perc-ask').addEventListener('click', askBoth);
  $('perc-how').addEventListener('change', function () {
    if (!C.proj) return; C.proj.perception.describe_with = $('perc-how').value;
    C.saveProject({ perception: { describe_with: $('perc-how').value } });   // asked for with each call: nothing restarts
  });

  /* ───────── with the project ───────── */
  function onProject() {
    tries = []; shown = null; lastAsk = null; busy = false;
    $('perc-res').hidden = true; $('perc-tries').hidden = true; $('perc-two').hidden = true; $('perc-step').textContent = ''; $('perc-word').value = '';
    var cams = C.proj && C.proj.cameras && C.proj.cameras.length, on = has() && !!cams;
    $('perc-off').hidden = on; $('perc-on').hidden = !on;
    if (!on) $('perc-off').textContent = !cams ? 'This project has no camera: there is nothing to look with.' : 'The perception tester is not in this run. Restart the project to get it.';
    $('perc-go').disabled = !on; $('perc-ask').disabled = !on;
    $('perc-how').value = (C.proj && C.proj.perception && C.proj.perception.describe_with) || 'auto';
    tryOptions(); renderList();
  }
  tulip.onProject = (tulip.onProject || []).concat([onProject]);
  tulip.onLookFor = (tulip.onLookFor || []).concat([function () { if (C.proj) { renderList(); onReady(); } }]);
  function onReady() { var cams = C.proj && C.proj.cameras && C.proj.cameras.length, on = has() && !!cams; $('perc-off').hidden = on; $('perc-on').hidden = !on; $('perc-go').disabled = !on || busy; $('perc-ask').disabled = !on || busy; tryOptions(); }
  tulip.perception = { tries: function () { return tries; }, shown: function () { return shown; }, lastAsk: function () { return lastAsk; }, tryWords: tryWords, askBoth: askBoth, busy: function () { return busy; } };
})();
