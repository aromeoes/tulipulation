/* Tulipulation: Dimensional Cloud. Sign-in and uploads are DimOS's own, reached through the dimos gateway
   (cloud/account, cloud/login, cloud/uploads): the same login and upload queue Desktop's Recordings app uses.
   Sign-in is DimOS's device login: the app shows a one-time code and the address to enter it at; the gateway
   stores the machine's login. Nothing is uploaded unless an upload button is pressed. */
(function () {
  'use strict';
  var tulip = window.tulip, C = tulip.ctx, $ = C.$, el = C.el, GW = tulip.GW, http = tulip.http;
  var cloud = { account: null, uploads: [], byPath: {}, timer: 0, error: '' };
  tulip.cloud = cloud;
  function signedIn() { return !!(cloud.account && cloud.account.loggedIn); }
  /** The account's address as shown. Recordings of the screen made by the checks set window.__tulipMaskEmail, so that nobody's address ends up in a video or a screenshot. */
  function who(a) { return a && a.email ? (window.__tulipMaskEmail ? 'you@example.com' : a.email) : ''; }
  /* The login's states, as DimOS's gateway reports them: idle, starting, pending (a code to enter), then approved,
     denied, expired or failed. "approved" arrives a moment before the gateway's cached account says loggedIn (it
     caches the account for 20 s), so an approved login that is not signed in yet is still in progress: the account
     is then asked for afresh. The page used to stop looking at "approved" and showed the sign-in state until a
     reload. Plain polling, once a second while a login runs: no long request for a proxy to cut. */
  function loginState() { return ((cloud.account || {}).login || {}).state || 'idle'; }
  function inProgress() { var st = loginState(); return st === 'starting' || st === 'pending' || (st === 'approved' && !signedIn()); }
  var asked = 0;
  function refresh() {
    if (cloud.frozen) return Promise.resolve();   // a check has put its own account state in the page
    var mine = ++asked, fresh = loginState() === 'approved' && !signedIn();
    return Promise.all([http('GET', GW + 'cloud/account' + (fresh ? '?fresh=true' : '')), http('GET', GW + 'cloud/uploads')]).then(function (r) {
      if (mine !== asked || cloud.frozen) return;
      take(r[0], r[1]);
    }).catch(function (e) { if (mine !== asked) return; cloud.error = e.message; ui(); again(inProgress() ? 2000 : 15000); });
  }
  function again(ms) { clearTimeout(cloud.timer); cloud.timer = setTimeout(refresh, ms); }
  /** Take an account and upload answer: redraw what changed, also an open popup, and decide when to look next. */
  function take(account, uploads) {
    var before = popupKey();
    cloud.account = account; if (uploads) { cloud.uploads = uploads.uploads || []; cloud.byPath = uploads.byPath || {}; } cloud.error = account.error || '';
    ui();
    if ($('cloud-pop') && popupKey() !== before) { C.closeMenu(); popup(); }
    var busy = cloud.uploads.some(function (u) { return u.state === 'queued' || u.state === 'uploading'; });
    if (!cloud.frozen) again(inProgress() ? 1000 : busy ? 1000 : 15000);
  }
  cloud.take = take;
  function popupKey() { var a = cloud.account || {}, l = a.login || {}; return [signedIn(), a.email, l.state, l.code, l.error, cloud.error].join('|'); }
  function ui() {
    var a = cloud.account, on = signedIn();
    $('cloud-btn').textContent = on ? 'Dimensional Cloud: ' + (who(a) || 'signed in') : inProgress() ? 'Signing in to Dimensional Cloud…' : 'Sign in to Dimensional Cloud';
    $('cloud-btn').dataset.state = on ? 'in' : 'out';
    $('save-up').disabled = !on; $('save-up').title = on ? '' : 'Sign in to Dimensional Cloud to upload';
    if (tulip.renderCloud) tulip.renderCloud(); else if (tulip.renderRecs) tulip.renderRecs();
  }
  /** The gateway's reason for a failed upload, as one plain sentence without a trailing full stop. */
  function plain(text) { text = String(text || 'the upload failed').replace(/\s+/g, ' ').trim(); if (text.length > 220) text = text.slice(0, 217) + '…'; return text.replace(/[.\s]+$/, ''); }
  /** What the recordings list shows for a file: {state: none | queued | uploading | done | failed, progress, link, error}. */
  /* The console's address of ONE recording. DimOS's own command prints it after an upload (dimos/cloud/cli.py, "print
     Console link after upload": <console>/console/data?open=<upload id>). Built only from what came back for this
     upload: the id the cloud gave it and the console's data page the gateway derives from the cloud's address. With
     either missing, or a data page of another shape, there is no such address and the data page itself is the link. */
  function recordingLink(dataPage, uploadId) {
    if (!dataPage || !uploadId) return null;
    try { var u = new URL(dataPage); if (!/\/console\/data\/?$/.test(u.pathname)) return null; u.search = '?open=' + encodeURIComponent(uploadId); u.hash = ''; return u.toString(); } catch (e) { return null; }
  }
  cloud.recordingLink = recordingLink;
  function done(dataPage, uploadId, at) { var exact = recordingLink(dataPage, uploadId); return { state: 'done', link: exact || dataPage || null, exact: !!exact, page: dataPage || null, uploadId: uploadId || null, at: at || null }; }
  /* `kept`: what was stored with the episode when it was uploaded ({upload_id, console}); used when the gateway no
     longer lists the file (it remembers uploads by path, and a renamed episode has another path). */
  cloud.of = function (path, kept) {
    var up = cloud.uploads.filter(function (u) { return u.path === path; }).pop(), was = cloud.byPath[path];
    if (up && (up.state === 'queued' || up.state === 'uploading')) return { state: up.state, id: up.id, progress: up.bytesTotal ? up.bytesDone / up.bytesTotal : 0, waiting: up.state === 'queued' && up.error ? plain(up.error) : '' };
    if (up && up.state === 'failed') return { state: 'failed', id: up.id, error: plain(up.error), progress: up.bytesTotal ? up.bytesDone / up.bytesTotal : 0 };
    if (was && !was.changed) return done(was.link, was.uploadId, was.uploadedAt);
    if (cloud.refused && cloud.refused.path === path && !(up && up.state === 'done')) return { state: 'failed', error: cloud.refused.error };
    if (up && up.state === 'done') return done(up.link, up.uploadId, up.finishedAt);
    if (kept && kept.upload_id && !was) return done(kept.console, kept.upload_id, kept.uploaded_at);
    return { state: 'none' };
  };
  cloud.signedIn = signedIn; cloud.render = ui; cloud.refresh = refresh; cloud.popup = function () { popup(); };
  /** Queue a recording file for upload (only ever called from an upload button). */
  cloud.upload = function (path) {
    if (!signedIn()) return Promise.reject(new Error('sign in to Dimensional Cloud first'));
    // a failed upload of this file is tried again as the same upload (the gateway's retry), anything else is new;
    // the kind is the cloud's word for a DimOS recording (it accepts recording, video, pointcloud, log, blob)
    var failed = cloud.uploads.filter(function (u) { return u.path === path; }).pop(), body = failed && (failed.state === 'failed' || failed.state === 'cancelled') ? { retry: failed.id } : { path: path, kind: 'recording' };
    return http('POST', GW + 'cloud/uploads', body).then(function () { return refresh(); }).catch(function (e) { cloud.refused = { path: path, error: plain(e.message), at: Date.now() }; if (tulip.renderRecs) tulip.renderRecs(); C.notify('Dimensional Cloud', 'Could not start the upload: ' + e.message); });
  };
  cloud.view = function (path, kept) { var s = cloud.of(path, kept); if (s.link) window.open(s.link, '_blank', 'noopener'); };
  /** What the link of an uploaded episode opens, in words (the green mark's tooltip). */
  cloud.says = function (s) { return !s.link ? 'In Dimensional Cloud' : s.exact ? 'In Dimensional Cloud: opens this recording in the console' : 'In Dimensional Cloud: opens your data page in the console (there is no address for this one recording)'; };

  // the sign-in popup: DimOS's device login (a code to enter at an address), or who is signed in
  function line(m, text, cls) { var e = el('p', cls || '', text); m.appendChild(e); return e; }
  function popup() {
    C.openMenu($('cloud-btn'), function (m) {
      m.classList.add('pop'); m.classList.add('cloudp'); m.id = 'cloud-pop';
      var a = cloud.account || {}, login = a.login || {}, st = login.state || 'idle';
      m.dataset.state = signedIn() ? 'in' : st;
      if (signedIn()) {
        m.appendChild(el('span', 'hd', 'Signed in to Dimensional Cloud'));
        line(m, 'Signed in as ' + (who(a) || 'this machine\'s account') + '.').id = 'cloud-who';
        line(m, 'Recordings can be uploaded from their row or from the save dialog.', 'muted');
        var acts = el('div', 'acts'), out = el('button', 'btn quiet', 'Sign out of this machine…'); out.type = 'button'; out.dataset.act = 'signout';
        out.addEventListener('click', function () {
          if (out.dataset.sure !== '1') { out.dataset.sure = '1'; out.textContent = 'Press again to sign this machine out'; return; }
          C.closeMenu(); http('DELETE', GW + 'cloud/login').then(refresh);
        });
        acts.appendChild(out); m.appendChild(acts); return;
      }
      m.appendChild(el('span', 'hd', 'Sign in to Dimensional Cloud'));
      if (st === 'pending' && login.code) {
        var step = line(m, 'Open ', ''); var link = document.createElement('a'); link.href = login.urlComplete || login.url; link.target = '_blank'; link.rel = 'noopener'; link.textContent = String(login.url || '').replace(/^https?:\/\//, ''); link.id = 'cloud-url';
        step.appendChild(link); step.appendChild(document.createTextNode(' on any device and enter this code:'));
        var code = el('div', 'code'); code.id = 'cloud-code'; code.appendChild(el('span', 'digits', login.code));
        var copy = el('button', 'btn', 'Copy'); copy.type = 'button'; copy.dataset.act = 'copy';
        copy.addEventListener('click', function () {
          var done = function () { copy.textContent = 'Copied'; setTimeout(function () { copy.textContent = 'Copy'; }, 1500); };
          if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(login.code).then(done, function () { copy.textContent = 'Select it and copy'; }); else copy.textContent = 'Select it and copy';
        });
        code.appendChild(copy); m.appendChild(code);
        var w = line(m, '', 'muted wait'); w.innerHTML = '<span class="spin"></span>'; w.appendChild(document.createTextNode('Waiting for you to confirm it there. This closes by itself.'));
        var acts2 = el('div', 'acts'), cancel = el('button', 'btn quiet', 'Cancel'); cancel.type = 'button'; cancel.dataset.act = 'cancel';
        cancel.addEventListener('click', function () { C.closeMenu(); http('GET', GW + 'cloud/account').then(function (now) { if (/starting|pending/.test((now.login || {}).state || '')) return http('DELETE', GW + 'cloud/login'); }).then(refresh); });   // never a sign-out: only cancels a login in progress
        acts2.appendChild(cancel); m.appendChild(acts2);
      } else if (st === 'approved') {
        var ok = line(m, '', 'wait'); ok.innerHTML = '<span class="spin"></span>'; ok.appendChild(document.createTextNode('Confirmed. Signing this machine in…'));
      } else {
        line(m, st === 'starting' ? 'Asking Dimensional Cloud for a one-time code…' : 'You get a one-time code and an address to enter it at. Uploads stay off until you are signed in.', 'muted');
        var why = st === 'failed' ? 'The last try did not work: ' + plain(login.error || 'no reason given') + '.' : st === 'expired' ? 'The last code ran out before it was confirmed.' : st === 'denied' ? 'The last code was refused at the console.' : cloud.error ? 'Dimensional Cloud could not be asked: ' + plain(cloud.error) + '.' : '';
        if (why) line(m, why, 'why').id = 'cloud-why';
        var acts3 = el('div', 'acts'), go = el('button', 'btn pri', st === 'starting' ? 'Asking…' : 'Get a one-time code'); go.type = 'button'; go.dataset.act = 'start'; go.disabled = st === 'starting';
        go.addEventListener('click', function () { go.disabled = true; go.textContent = 'Asking…'; http('POST', GW + 'cloud/login', {}).then(function () { return refresh(); }).catch(function (e) { cloud.error = e.message; if ($('cloud-pop')) { C.closeMenu(); popup(); } }); });
        acts3.appendChild(go); m.appendChild(acts3);
      }
    });
  }
  $('cloud-btn').addEventListener('click', popup);
  $('save-up').addEventListener('click', function () { if (!signedIn() || !tulip.saveEpisode) return; tulip.saveEpisode().then(function (e) { if (e && e.path) cloud.upload(e.path); }); });
  ui(); refresh();
})();
