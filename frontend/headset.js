/* Tulipulation: the Headset tab. Headset teleop is DimOS's local WebXR teleop (ArmTeleopModule): the blueprint serves
   a page over HTTPS that the headset opens; the arm follows the right controller while its grip is held, the trigger
   works the gripper, and B / Y start, stop and discard episodes (DimOS's EpisodeMonitorModule reads the buttons). */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, api = tulip.api;
  var seen = 0, off = null, timer = 0, host = null;
  function running() { return Object.values(tulip.modsAll ? tulip.modsAll() : {}).indexOf('ArmTeleopModule') >= 0; }
  function ui() {
    var on = !!(C.proj && C.proj.headset) && running();
    $('vr-off').hidden = on; $('vr-wait').hidden = !on;
    if (!on) return;
    var names = (host && host.names) || [location.hostname], port = (host && host.headset_port) || 8453;
    $('vr-url').textContent = 'https://' + names[0] + ':' + port + '/teleop';
    $('vr-alt').textContent = names.length > 1 ? 'or https://' + names[1] + ':' + port + '/teleop on the same network. The page uses the machine\'s own certificate: accept the browser\'s warning once.' : 'The page uses the machine\'s own certificate: accept the browser\'s warning once.';
    var live = performance.now() - seen < 2500 && seen > 0;
    $('vr-state').classList.toggle('busy', !live); $('vr-state-txt').textContent = live ? 'Headset connected' : 'Waiting for a headset';
    tulip.headsetConnected = live;
  }
  function onProject(p) {
    if (off) { try { off(); } catch (e) {} off = null; } clearInterval(timer); seen = 0;
    api.get('host').then(function (h) { host = h; ui(); }).catch(function () {});
    // controller poses arrive only while a headset is in the session
    if (p.headset) C.busReady.then(function (bus) { off = bus.subscribe('right_cartesian_command', function () { seen = performance.now(); }); timer = setInterval(ui, 700); });
    ui();
  }
  // On the real arm a restart switches the motors off: the band's Restart asks to fold the arm first, then for the held
  // confirmation again (the app's relaunch refuses on the real arm). In simulation and Camera only, a plain relaunch.
  function set(on) {
    if (!C.proj) return; C.proj.headset = on;
    C.saveProject({ headset: on }).then(function () { if (tulip.real === 'real') $('restart').click(); else tulip.relaunch(); });
  }
  $('vr-start').addEventListener('click', function () { set(true); });
  $('vr-stop').addEventListener('click', function () { set(false); });
  tulip.onProject = (tulip.onProject || []).concat([onProject]);
})();
