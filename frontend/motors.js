/* The Motors panel: each motor of the real OpenYAM as it reports itself on the arm's CAN bus, read from the run's
   MotorHealth module (src/tulipulation/motor_health.py), which only listens: the motors answer DimOS's own commands.
   In the dock on real hardware only (app.js puts it there when the run has the module).
   - One row per motor: its state in words (a fault in Ember), position in rad and degrees, velocity, torque, the
     MOSFET and rotor temperatures (Amber when warm, Ember when hot: thresholds from Damiao's limits, said in the
     panel's foot), and how long ago its last frame arrived ("no answer" when it is silent).
   - The header's note says the worst of it, so a minimised panel still shows a fault, a hot motor or a silent one.
   Read twice a second while the panel is in the dock and the page is visible. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, rpc = tulip.rpc;
  var EVERY_MS = 500, busy = false;
  //: a motor this warm (MOS or rotor, °C) lights the header's yellow circle: the owner's line, 2026-11-30 (on the real
  //: OpenYAM folded at rest joint 4's rotor reached 48 °C in 8 minutes); the rows keep Damiao's amber and red limits
  var WARM_DOT_C = 60;
  var M = tulip.motors = { last: null, error: null, reads: 0 };

  function shown() {
    var panel = document.querySelector('.panel[data-id="motors"]');
    return !!(C.launched && tulip.real === 'real' && tulip.mods().motorHealth && panel && $('dock').contains(panel));
  }
  function num(v, digits) { return v == null || !isFinite(v) ? '' : (Number(v.toFixed(digits)) || 0).toFixed(digits); }   // never "-0.00"
  function age(s) {
    if (s == null) return '';
    if (s < 1) return Math.round(s * 1000) + ' ms';
    if (s < 60) return s.toFixed(1) + ' s';
    return Math.floor(s / 60) + ' min ' + Math.round(s % 60) + ' s';
  }
  function cell(row, text, cls, small) {
    var td = el('td', cls || '', text);
    if (small) td.appendChild(el('small', '', small));
    row.appendChild(td);
    return td;
  }
  /** What the header's note says, the worst first: faults, motors that do not answer, hot ones, warm ones. */
  function summary(r, ms) {
    var faults = ms.filter(function (m) { return m.answering && m.fault; });
    var silent = ms.filter(function (m) { return !m.answering; });
    var hot = ms.filter(function (m) { return m.answering && (m.mos_heat === 'hot' || m.rotor_heat === 'hot'); });
    var warm = ms.filter(function (m) { return m.answering && hot.indexOf(m) < 0 && (m.mos_heat === 'warm' || m.rotor_heat === 'warm'); });
    function names(list) { return list.map(function (m) { return m.label; }).join(', '); }
    if (!r.ok && !ms.some(function (m) { return m.answering; })) return { text: 'not listening: ' + (r.why || 'unknown'), alert: 'fault' };
    if (silent.length === ms.length) return { text: r.interface + ' · no motor answers', alert: 'fault' };
    var said = faults.map(function (m) { return m.label + ': ' + m.state_text; });
    if (silent.length) said.push(names(silent) + ': no answer');
    if (hot.length) said.push(names(hot) + ': hot');
    if (warm.length) said.push(names(warm) + ': warm');
    if (said.length) return { text: said.join(' · '), alert: faults.length || silent.length ? 'fault' : hot.length ? 'hot' : 'warm' };
    var rate = Math.min.apply(null, ms.map(function (m) { return m.rate_hz || 0; }));
    return { text: r.interface + ' · ' + ms.length + ' motors answer' + (rate ? ', ' + Math.round(rate) + ' frames/s each' : ''), alert: '' };
  }
  function render(r) {
    M.last = r;
    var ms = (r && r.motors) || [], body = $('motors-rows'), sub = $('motors-sub');
    delete $('motors-table').dataset.stale;
    $('motors-wait').hidden = !!ms.length;
    $('motors-box').hidden = !ms.length;
    if (!ms.length) $('motors-wait').textContent = r && r.why ? 'Not listening to the motors: ' + r.why : 'Listening to the arm\'s motors…';
    body.innerHTML = '';
    ms.forEach(function (m) {
      var tr = el('tr'), heard = m.age_s != null;
      tr.dataset.motor = m.joint;
      tr.dataset.state = heard ? m.state_text : 'unknown';
      if (heard && m.fault) tr.dataset.fault = '1';
      if (!m.answering) tr.dataset.silent = '1';
      tr.title = m.motor + ' (' + m.model + '): commands on 0x' + m.send_id.toString(16).toUpperCase().padStart(2, '0') + ', answers on 0x' + m.reply_id.toString(16).toUpperCase().padStart(2, '0')
        + (heard ? '. Last frame ' + m.raw + (m.answering ? ', ' + m.rate_hz + ' frames/s' : '') : '. Not heard since the run started') + '.';
      cell(tr, m.label);
      var st = cell(tr, heard ? m.state_text : 'not heard', 'st'); st.insertBefore(el('i'), st.firstChild);
      cell(tr, heard ? num(m.position_rad, 3) + ' rad' : '', '', heard ? num(m.position_deg, 1) + '°' : '');
      cell(tr, heard ? num(m.velocity_rad_s, 2) + ' rad/s' : '');
      cell(tr, heard ? num(m.torque_nm, 2) + ' N·m' : '');
      var mos = cell(tr, heard ? m.mos_c + ' °C' : ''); if (heard && m.mos_heat !== 'ok') mos.dataset.heat = m.mos_heat;
      var rot = cell(tr, heard ? m.rotor_c + ' °C' : ''); if (heard && m.rotor_heat !== 'ok') rot.dataset.heat = m.rotor_heat;
      cell(tr, m.answering ? age(m.age_s) : 'no answer', 'age', !m.answering && heard ? age(m.age_s) + ' ago' : '');
      body.appendChild(tr);
    });
    // the yellow circle in the header (seen with the panel minimised, its default): a motor above WARM_DOT_C, MOS or rotor
    var warm = ms.filter(function (m) { return m.answering && Math.max(m.mos_c || 0, m.rotor_c || 0) > WARM_DOT_C; }), dot = $('motors-hot');
    dot.hidden = !warm.length;
    dot.title = warm.length ? 'Above ' + WARM_DOT_C + ' °C: ' + warm.map(function (m) { return m.label + ' (MOS ' + m.mos_c + ' °C, rotor ' + m.rotor_c + ' °C)'; }).join(', ') : '';
    dot.setAttribute('aria-label', dot.title || 'No motor above ' + WARM_DOT_C + ' °C');
    M.warm = warm.map(function (m) { return m.joint; });
    var said = ms.length ? summary(r, ms) : { text: r && r.why ? 'not listening' : '', alert: r && r.why ? 'fault' : '' };
    sub.textContent = said.text; sub.hidden = !said.text;
    if (said.alert) sub.dataset.alert = said.alert; else delete sub.dataset.alert;
    var L = (r && r.limits) || {}, foot = $('motors-foot');
    foot.innerHTML = '';
    if (!L.mos_c) { foot.hidden = true; return; }
    foot.hidden = false;
    foot.appendChild(document.createTextNode('Heard on ' + (r.interface || 'the arm\'s bus') + ', never asked: the motors answer DimOS\'s own commands and this panel sends nothing. '));
    var b = el('b', '', 'Amber from ' + (L.mos_c - L.warm_below_c) + ' °C MOS and ' + (L.rotor_c - L.warm_below_c) + ' °C rotor, red from ' + (L.mos_c - L.hot_below_c) + ' and ' + (L.rotor_c - L.hot_below_c) + ':');
    foot.appendChild(b);
    foot.appendChild(document.createTextNode(' ' + L.warm_below_c + ' and ' + L.hot_below_c + ' degrees under Damiao\'s limits (its manuals): the driver switches a motor off above ' + L.mos_c + ' °C, the coil above its own setting, recommended at most ' + L.rotor_c + ' °C. "No answer": no frame for ' + L.silent_after_s + ' s.'));
  }
  M.render = render;
  function poll() {
    if (busy || document.hidden || !shown()) return;
    busy = true;
    rpc('motorHealth', 'motor_health').then(function (r) { M.error = null; M.reads++; render(r); })
      .catch(function (e) {
        // the readings shown are the last ones read, greyed; the note says why they are not new
        M.error = e.message;
        var sub = $('motors-sub'); sub.textContent = 'not read: ' + e.message; sub.hidden = false; sub.dataset.alert = 'fault';
        $('motors-table').dataset.stale = '1';
      })
      .then(function () { busy = false; });
  }
  M.poll = poll;
  setInterval(poll, EVERY_MS);
  tulip.onProject = (tulip.onProject || []).concat([function () { M.last = null; render(null); poll(); }]);
  render(null);
})();
