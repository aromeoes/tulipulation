/* Tulipulation: the agent panel. The chat talks to DimOS's own agent (the one `dimos humancli` talks to) through the
   blueprint's AgentChat module: text in with `say`, the conversation (replies, tool calls, tool results) out with
   `chat_since`. Without an API key the agent is not part of the blueprint and the panel asks for one. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, api = tulip.api, rpc = tulip.rpc;
  var seen = 0, timer = 0, run = 0, calls = [], lastArgs = {};
  var MARK = '<svg class="sym" viewBox="0 0 154.909 64.8349" aria-hidden="true"><use href="#dim-symbol"/></svg>';
  /* The agent's side: its mark in a small tile beside the bubble. `working`: Cobalt, the turn still running. */
  function agentRow(m, working) { var row = el('div', 'arow' + (working ? ' working' : '')), ava = el('span', 'ava'); ava.innerHTML = MARK; row.appendChild(ava); row.appendChild(m); return row; }
  function say(who, text, extra) {
    var m = el('div', who === 'call' || who === 'result' ? 'call' : 'msg ' + who, text); if (who === 'result') m.classList.add('res'); if (extra) for (var k in extra) m.dataset[k] = extra[k];
    var thinking = $('chat').querySelector('.arow.thinking');
    if (who === 'ai') {
      // an answer lands while the agent was seen working: it takes the thinking bubble's place in Cobalt and settles to
      // Ink; an earlier answer (a reload, another page's turn) is Ink at once
      var row = agentRow(m, !!thinking); $('chat').insertBefore(row, thinking); if (thinking) { thinking.remove(); requestAnimationFrame(function () { requestAnimationFrame(function () { row.classList.remove('working'); }); }); }
    } else $('chat').insertBefore(m, thinking);   // while it thinks, the bubble stays the last thing in the chat
    $('chat').scrollTop = 1e6; return m;
  }
  /* While the agent works: a bubble on its side where the answer will appear (T1 of chat-variations: three small
     squares that take turns, what it is doing, the running seconds), in Cobalt. Gone when the turn ends. */
  var CAMERA_TOOLS = ['detect', 'describe_picture', 'scan_objects', 'localize', 'seen_things', 'object_positions', 'scan_scene'];
  function drawThinking() {
    var st = status, chat = $('chat'), row = chat.querySelector('.arow.thinking');
    if (!(st && st.working && st.doing) || chat.hidden) { if (row) row.remove(); return; }
    if (!row) {
      var m = el('div', 'msg ai'), tk = el('div', 'tk'); tk.innerHTML = '<span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>';
      tk.appendChild(el('span', 'what')); tk.appendChild(el('span', 'secs')); m.appendChild(tk);
      row = agentRow(m, true); row.classList.add('thinking'); row.setAttribute('role', 'status'); chat.appendChild(row); chat.scrollTop = 1e6;
    }
    var d = st.doing, since = (performance.now() - statusAt) / 1000;
    var asked = (lastArgs[d.tool] || {}).name, into = d.tool === 'place_into' && (lastArgs[d.tool] || {}).pose, what = d.what === 'thinking' ? 'Thinking' : CAMERA_TOOLS.indexOf(d.tool) >= 0 ? 'Looking with the camera' : d.tool === 'go_to_saved_pose' && asked ? 'Going to \u2018' + asked + '\u2019' : into ? 'Placing into the container below \u2018' + into + '\u2019' : 'Running ' + d.tool;
    row.querySelector('.what').textContent = what; row.querySelector('.secs').textContent = clock(d.for_s + since); row.dataset.tool = d.tool || '';
  }
  function setBusy(b) {
    C.agentBusy = b; $('agent-state').textContent = b ? 'working' : 'idle'; $('say-in').placeholder = b ? 'The agent is working…' : 'Ask or tell the robot';
    if (tulip.drawHold) tulip.drawHold();   // who has the arm: one answer for the page (app.js)
  }
  // The suggestions. What needs to know where things are (the pick and place skills) is off, with the reason, while the
  // run has no such skills; asking what is in the picture works whenever DimOS's scene registration is in the run.
  var BLIND = ['Where is the arm?', 'Go home', 'Open the gripper'];
  // The suggestions name nothing by themselves: the thing to pick is the first word of the project's list that is not
  // the bench's own container, and the place is the container the scene says is fixed to the table (its label).
  function seeing() {
    var words = tulip.lookFor ? tulip.lookFor() : [], scene = (tulip.sceneThings && tulip.sceneThings()) || { things: {} }, fixed = null, own = [];
    Object.keys(scene.things || {}).forEach(function (k) { var t = scene.things[k]; if (t.fixed) { fixed = fixed || t; own = own.concat((t.look_for || []).map(function (w) { return w.toLowerCase(); })); } });
    var thing = words.filter(function (w) { return own.indexOf(w.toLowerCase()) < 0; })[0];
    return ['What do you see?'].concat(thing ? ['Pick up the ' + thing] : []).concat(thing && fixed ? ['Put it in the ' + fixed.label] : []);
  }
  tulip.onLookFor = (tulip.onLookFor || []).concat([function () { if (C.proj && !$('sugg').hidden) suggest(); }]);   // the chips name the list's things
  function suggest() {
    var places = !!tulip.mods().pick, picture = places || !!tulip.mods().scene, why = (tulip.sight && tulip.sight.why) || 'The agent cannot see in this run';
    $('sugg').innerHTML = '';
    seeing().forEach(function (t, i) {
      var on = i === 0 ? picture : places, b = el('button', 'chip', t); b.type = 'button'; b.dataset.sight = '1'; b.disabled = !on;
      b.title = on ? '' : why + (picture ? ': the agent sees the picture, but not where things are' : ': the agent cannot see yet'); b.addEventListener('click', function () { ask(t); }); $('sugg').appendChild(b);
    });
    if (!places) BLIND.forEach(function (t) { var b = el('button', 'chip', t); b.type = 'button'; b.addEventListener('click', function () { ask(t); }); $('sugg').appendChild(b); });
  }
  tulip.agentChips = function () { if (tulip.mods().agent) suggest(); };
  function fmtArgs(a) { if (a == null) return ''; if (typeof a === 'string') { try { a = JSON.parse(a); } catch (e) { return a; } } return Object.keys(a).map(function (k) { return k + '=' + JSON.stringify(a[k]); }).join(', '); }
  /* The status line, under the messages: while the agent works, what it is doing (thinking, a tool by its name,
     waiting for the arm), this turn's running time and the tokens the provider has reported so far; afterwards the
     turn's summary, until the next message. The figures are the model provider's own counts as they came with each
     reply (src/tulipulation/turns.py says what they include); nothing is estimated and no price is shown. */
  var status = null, statusAt = 0, lineTimer = 0, turnMsg = {}, summed = {};
  function num(n) { return Number(n || 0).toLocaleString('en-US'); }
  function clock(s) { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); }
  function tokens(t) {
    if (!t) return '';
    var out = num(t.in) + ' in' + (t.cached ? ' (' + num(t.cached) + ' cached)' : '') + ' / ' + num(t.out) + ' out';
    if (t.tools_in || t.tools_out) out += ' + ' + num(t.tools_in + t.tools_out) + ' inside tools';
    if (t.unknown_calls) out += ' · ' + t.unknown_calls + (t.unknown_calls === 1 ? ' reply' : ' replies') + ' not counted';
    return out;
  }
  function turnSay(t) { return t.seconds.toFixed(1) + ' s · ' + tokens(t) + ' tokens · ' + t.tools + (t.tools === 1 ? ' tool call' : ' tool calls') + (t.failed_tools ? ' (' + t.failed_tools + ' failed)' : ''); }
  function drawLine() {
    drawThinking();
    var line = $('agent-line'), st = status;
    if (!st || !tulip.mods().agent) { line.hidden = true; return; }
    line.hidden = false;
    var since = (performance.now() - statusAt) / 1000, total = st.session ? st.session.in + st.session.out + st.session.tools_in + st.session.tools_out : 0;
    line.title = st.session && st.session.turns ? 'This session: ' + num(total) + ' tokens in ' + st.session.turns + (st.session.turns === 1 ? ' turn' : ' turns') + ' (' + num(st.session.in) + ' in, ' + num(st.session.out) + ' out' + (st.session.tools_in + st.session.tools_out ? ', ' + num(st.session.tools_in + st.session.tools_out) + ' inside tools' : '') + '). Counted by the model provider; a watch memory, if on, is not included.' : 'Tokens are counted by the model provider, per reply.';
    if (st.working && st.doing) {
      var d = st.doing, pose = d.tool === 'go_to_saved_pose' && (lastArgs[d.tool] || {}).name, into = d.tool === 'place_into' && (lastArgs[d.tool] || {}).pose, what = d.what === 'thinking' ? 'Thinking' : pose ? 'Going to \u2018' + pose + '\u2019' : into ? 'Placing into the container below \u2018' + into + '\u2019' : d.what === 'arm' ? 'Waiting for the arm: ' + d.tool : 'Calling ' + d.tool + (d.more ? ' and ' + d.more + ' more' : '');
      if (C.estop) what = 'E-STOP is on: ' + (d.tool ? d.tool + ' is stopped' : 'the turn is waiting');
      line.dataset.state = C.estop ? 'stopped' : 'working';
      $('agent-doing').textContent = what + (d.what === 'thinking' ? '' : ' · ' + clock(d.for_s + since));
      $('agent-fig').textContent = 'turn ' + clock(st.turn.seconds + since) + ' · ' + tokens(st.turn) + ' tokens';
      $('agent-stop').hidden = d.what === 'thinking' || d.for_s + since < 8;   // offered once a tool has been out for a while
    } else {
      line.dataset.state = st.last && st.last.failed_tools ? 'error' : 'idle';
      $('agent-doing').textContent = st.last ? 'Last turn' : 'Idle';
      // compact: the time, the tokens in one number, the tool calls; the breakdown is in the tooltip and under the message
      $('agent-fig').textContent = st.last ? st.last.seconds.toFixed(1) + ' s · ' + num(st.last.in + st.last.out + st.last.tools_in + st.last.tools_out) + ' tokens · ' + st.last.tools + (st.last.tools === 1 ? ' tool call' : ' tool calls') + (st.last.failed_tools ? ' (' + st.last.failed_tools + ' failed)' : '') : '';
      if (st.last) line.title = 'Last turn: ' + turnSay(st.last) + '. ' + line.title;
      $('agent-stop').hidden = true;
    }
  }
  function takeStatus(r) {
    status = r.status || null; statusAt = performance.now();
    // every finished turn's figures also go under that turn's last message, so that earlier turns can be compared
    var chat = $('chat'), atEnd = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 60;
    (r.ended || []).forEach(function (t) {
      if (!turnMsg[t.n]) return;
      // (a turn's figures can still grow by its last reply, and its last message can come after them: they follow)
      var f = summed[t.n]; if (!f) { f = summed[t.n] = el('span', 'mfig'); f.dataset.turn = t.n; }
      f.textContent = turnSay(t); if (f.parentNode !== turnMsg[t.n] || f !== turnMsg[t.n].lastChild) turnMsg[t.n].appendChild(f);
    });
    drawLine();
    if (atEnd) chat.scrollTop = 1e6;   // the line under the chat takes room: the newest message stays in view
  }
  $('agent-stop').addEventListener('click', giveUp);
  /* Stop waiting: tools that have not answered answer "stopped by the person" and the turn ends. It does not halt the arm. */
  function giveUp() { return tulip.mods().tester ? rpc('tester', 'give_up').catch(function () {}) : Promise.resolve(); }
  function show(e) {
    if (e.kind === 'human') say('me', e.text);
    else if (e.kind === 'ai') {
      var m = say('ai', e.parts ? '' : e.text); if (e.turn) turnMsg[e.turn] = m;
      // the two answers to "What do you see?": each part under the name of what answered it in this turn, as the
      // tools' results said it (the agent does not write these names)
      if (e.parts) { m.classList.add('two'); e.parts.forEach(function (p) { var part = el('div', 'mpart'); part.dataset.kind = p.kind; if (p.kind !== 'text') part.appendChild(tulip.byLabel(p.by, p.kind)); part.appendChild(el('span', 'mtxt', p.text)); m.appendChild(part); }); }
    }
    else if (e.kind === 'call') { calls.push(e.tool); lastArgs[e.tool] = e.args || {}; say('call', e.tool + '(' + fmtArgs(e.args) + ')', { tool: e.tool }); }
    else if (e.kind === 'result') {
      var r = say('result', '→ ' + (e.text.length > 600 ? e.text.slice(0, 600) + '…' : e.text), { tool: e.tool || '' }); if (e.failed || /^Error running tool/.test(e.text)) { r.classList.add('bad'); r.dataset.failed = '1'; }
      if (e.by) { r.dataset.by = e.by; r.insertBefore(tulip.byLabel(e.by, e.kind_of), r.firstChild); }   // who gave this answer
      // the agent saved a pose: the project's poses are read again, so that it is in the Poses panel at once
      if (e.tool === 'save_current_pose' && tulip.reloadPoses) tulip.reloadPoses();
    }
    // what really happened, looked up by the app after a pick or a place (not something the agent said)
    else if (e.kind === 'check') { var c = say('result', (e.ok ? '✓ ' : '✗ ') + e.text, { tool: e.tool || '', check: e.ok ? 'ok' : 'bad' }); c.classList.add('check'); c.classList.add(e.ok ? 'good' : 'bad'); }
    $('chat').scrollTop = 1e6;   // after the labels and parts are in: the newest stays in view
  }
  function poll(mine) {
    if (mine !== run || !tulip.mods().agent) return;
    rpc('agent', 'chat_since', [seen]).then(function (r) {
      if (mine !== run) return;
      r.entries.forEach(function (e) { show(e); seen = e.n + 1; });
      setBusy(!r.idle); takeStatus(r);
    }).catch(function () {}).then(function () { if (mine === run) timer = setTimeout(function () { poll(mine); }, 600); });
  }
  function ask(text) {
    text = String(text || '').trim(); if (!text) return;
    if (C.replay) { say('me', text); say('ai', 'A recording is playing. Go back to live first.'); return; }
    if (C.estop) { say('me', text); say('ai', 'E-STOP is on. Clear it and I can move again.'); return; }
    // one request at a time: a second one would be queued behind the first by DimOS's agent and answered out of order
    // A message sent while a turn is still out: a turn that hangs on a tool is ended first (the tools that wait answer
    // "stopped by the person"), then the new message is sent. While the arm moves the old rule stays: wait, or E-STOP.
    var doing = status && status.working && status.doing;
    if (C.agentBusy && doing && doing.what === 'arm') { var note = say('ai', 'The arm is still moving for your last request. Wait for the answer, or press E-STOP to halt the arm.'); note.dataset.local = 'busy'; return; }
    (C.agentBusy && doing && doing.what === 'tool' ? giveUp() : Promise.resolve()).then(function () { return rpc('agent', 'say', [text]); }).then(function () { setBusy(true); }).catch(function (e) { say('ai', 'The agent did not get that: ' + e.message); });
  }
  function agentOn(on, why) {
    $('keyask').hidden = on; $('chat').hidden = !on; $('sugg').hidden = !on; $('say').hidden = !on; $('key-err').hidden = true; if (!on) $('agent-line').hidden = true;
    if (!on && why) $('key-why').textContent = why;
  }
  function onProject(p) {
    run++; clearTimeout(timer); seen = 0; calls = []; $('chat').innerHTML = ''; setBusy(false);
    status = null; turnMsg = {}; summed = {}; $('agent-line').hidden = true;   // a new run: the figures start again
    if (tulip.mods().agent) {
      agentOn(true); suggest(); poll(run);
    } else {
      agentOn(false, p.has_key ? (tulip.real === 'real' ? REAL_LATER : 'This project has a key, but its blueprint was started without the agent. Paste the key again to restart with it.') : 'This project has no API key. Paste one to use the agent. It stays on this machine.');
    }
  }
  var REAL_LATER = 'Key saved. The agent starts the next time this project opens: put the arm in its resting position, then Close project and open it again in Real hardware.';
  $('keyask').addEventListener('submit', function (e) {
    e.preventDefault(); var key = $('key-in').value.trim(); if (!key) { $('key-err').hidden = false; $('key-err').textContent = 'Paste a key first.'; return; }
    // a key is plain ASCII with no spaces; a "…" means it was cut short when copied from a page or a terminal
    var odd = key.search(/[^\x21-\x7e]/);
    if (odd >= 0) { $('key-err').hidden = false; $('key-err').textContent = (key.charAt(odd) === '…' ? 'This key was cut short when it was copied (it has "…" in it). ' : 'This key has a character a key never has, at position ' + (odd + 1) + '. ') + 'Copy it again, whole, and paste it here.'; return; }
    var p = C.proj; $('key-in').value = '';
    api.post('projects/' + p.id + '/key', { api_key: key }).then(function () {
      p.has_key = true;
      // the agent is a module of the blueprint: it starts with it. On the real arm the app never restarts on its own
      // (the motors would switch off and the arm would drop), so the person reopens the project from rest.
      if (tulip.real === 'real') { $('key-why').textContent = REAL_LATER; return; }
      $('key-why').textContent = 'Restarting the project with the agent…';
      tulip.relaunch();
    }).catch(function (x) { $('key-err').hidden = false; $('key-err').textContent = x.status === 400 ? x.message : 'Could not save the key: ' + x.message; });
  });
  $('say').addEventListener('submit', function (e) { e.preventDefault(); var v = $('say-in').value; $('say-in').value = ''; ask(v); });
  tulip.onProject = (tulip.onProject || []).concat([onProject]);
  // E-STOP while the agent has the arm: said in the conversation, where the person is looking
  var wasStopped = false;
  setInterval(function () {
    var on = !!C.estop;
    if (on && !wasStopped && C.agentBusy && tulip.mods().agent) { var n = say('result', '■ E-STOP pressed: the arm is stopped. Nothing the agent does now can move it. Clear E-STOP, then ask again.', { check: 'bad' }); n.classList.add('check'); n.classList.add('bad'); n.dataset.local = 'estop'; }
    wasStopped = on;
  }, 200);
  tulip.agent = { ask: ask, calls: function () { return calls.slice(); }, seen: function () { return seen; } };
  clearInterval(lineTimer); lineTimer = setInterval(function () { if (status && status.working) drawLine(); }, 500);   // the timers run between two polls
  tulip.agentStatus = function () { return { status: status, line: $('agent-line').hidden ? null : { state: $('agent-line').dataset.state, doing: $('agent-doing').textContent, figures: $('agent-fig').textContent, title: $('agent-line').title } }; };
})();
