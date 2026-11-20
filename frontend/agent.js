/* Tulipulation: the agent panel. The chat talks to DimOS's own agent (the one `dimos humancli` talks to) through the
   blueprint's AgentChat module: text in with `say`, the conversation (replies, tool calls, tool results) out with
   `chat_since`. Without an API key the agent is not part of the blueprint and the panel asks for one. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, api = tulip.api, rpc = tulip.rpc;
  var seen = 0, timer = 0, run = 0, calls = [];
  function say(who, text, extra) { var m = el('div', who === 'call' || who === 'result' ? 'call' : 'msg ' + who, text); if (who === 'result') m.classList.add('res'); if (extra) for (var k in extra) m.dataset[k] = extra[k]; $('chat').appendChild(m); $('chat').scrollTop = 1e6; return m; }
  function setBusy(b) {
    C.agentBusy = b; $('agent-state').textContent = b ? 'working' : 'idle'; $('say-in').placeholder = b ? 'The agent is working…' : 'Ask or tell the robot';
    if (!C.replay) { $('owner').classList.toggle('busy', b); $('owner-txt').textContent = b ? 'The agent has the arm. E-STOP halts it.' : 'You have the arm'; }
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
  function show(e) {
    if (e.kind === 'human') say('me', e.text);
    else if (e.kind === 'ai') say('ai', e.text);
    else if (e.kind === 'call') { calls.push(e.tool); say('call', e.tool + '(' + fmtArgs(e.args) + ')', { tool: e.tool }); }
    else if (e.kind === 'result') { var r = say('result', '→ ' + (e.text.length > 600 ? e.text.slice(0, 600) + '…' : e.text), { tool: e.tool || '' }); if (e.failed || /^Error running tool/.test(e.text)) { r.classList.add('bad'); r.dataset.failed = '1'; } }
    // what really happened, looked up by the app after a pick or a place (not something the agent said)
    else if (e.kind === 'check') { var c = say('result', (e.ok ? '✓ ' : '✗ ') + e.text, { tool: e.tool || '', check: e.ok ? 'ok' : 'bad' }); c.classList.add('check'); c.classList.add(e.ok ? 'good' : 'bad'); }
  }
  function poll(mine) {
    if (mine !== run || !tulip.mods().agent) return;
    rpc('agent', 'chat_since', [seen]).then(function (r) {
      if (mine !== run) return;
      r.entries.forEach(function (e) { show(e); seen = e.n + 1; });
      setBusy(!r.idle);
    }).catch(function () {}).then(function () { if (mine === run) timer = setTimeout(function () { poll(mine); }, 600); });
  }
  function ask(text) {
    text = String(text || '').trim(); if (!text) return;
    if (C.replay) { say('me', text); say('ai', 'A recording is playing. Go back to live first.'); return; }
    if (C.estop) { say('me', text); say('ai', 'E-STOP is on. Clear it and I can move again.'); return; }
    // one request at a time: a second one would be queued behind the first by DimOS's agent and answered out of order
    if (C.agentBusy) { var note = say('ai', 'Still working on your last request. Wait for the answer, or press E-STOP to halt the arm.'); note.dataset.local = 'busy'; return; }
    rpc('agent', 'say', [text]).then(function () { setBusy(true); }).catch(function (e) { say('ai', 'The agent did not get that: ' + e.message); });
  }
  function agentOn(on, why) {
    $('keyask').hidden = on; $('chat').hidden = !on; $('sugg').hidden = !on; $('say').hidden = !on; $('key-err').hidden = true;
    if (!on && why) $('key-why').textContent = why;
  }
  function onProject(p) {
    run++; clearTimeout(timer); seen = 0; calls = []; $('chat').innerHTML = ''; setBusy(false);
    if (tulip.mods().agent) {
      agentOn(true); suggest(); poll(run);
    } else {
      agentOn(false, p.has_key ? 'This project has a key, but its blueprint was started without the agent. Paste the key again to restart with it.' : 'This project has no API key. Paste one to use the agent. It stays on this machine.');
    }
  }
  $('keyask').addEventListener('submit', function (e) {
    e.preventDefault(); var key = $('key-in').value.trim(); if (!key) { $('key-err').hidden = false; $('key-err').textContent = 'Paste a key first.'; return; }
    var p = C.proj; $('key-in').value = '';
    api.post('projects/' + p.id + '/key', { api_key: key }).then(function () {
      p.has_key = true; $('key-why').textContent = 'Restarting the project with the agent…';
      tulip.relaunch();   // the agent is a module of the blueprint: it starts with it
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
})();
