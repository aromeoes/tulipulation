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
  function refresh() {
    return Promise.all([http('GET', GW + 'cloud/account'), http('GET', GW + 'cloud/uploads')]).then(function (r) {
      cloud.account = r[0]; cloud.uploads = r[1].uploads || []; cloud.byPath = r[1].byPath || {}; cloud.error = r[0].error || ''; ui();
      var busy = cloud.uploads.some(function (u) { return u.state === 'queued' || u.state === 'uploading'; }) || /starting|pending/.test((r[0].login || {}).state || '');
      clearTimeout(cloud.timer); cloud.timer = setTimeout(refresh, busy ? 1000 : 15000);
    }).catch(function (e) { cloud.error = e.message; ui(); clearTimeout(cloud.timer); cloud.timer = setTimeout(refresh, 15000); });
  }
  function ui() {
    var a = cloud.account, on = signedIn();
    $('cloud-btn').textContent = on ? 'Dimensional Cloud: ' + (a.email || 'signed in') : 'Sign in to Dimensional Cloud';
    $('cloud-btn').dataset.state = on ? 'in' : 'out';
    $('save-up').disabled = !on; $('save-up').title = on ? '' : 'Sign in to Dimensional Cloud to upload';
    if (tulip.renderRecs) tulip.renderRecs();
  }
  /** The gateway's reason for a failed upload, as one plain sentence without a trailing full stop. */
  function plain(text) { text = String(text || 'the upload failed').replace(/\s+/g, ' ').trim(); if (text.length > 220) text = text.slice(0, 217) + '…'; return text.replace(/[.\s]+$/, ''); }
  /** What the recordings list shows for a file: {state: none | queued | uploading | done | failed, progress, link, error}. */
  cloud.of = function (path) {
    var up = cloud.uploads.filter(function (u) { return u.path === path; }).pop(), was = cloud.byPath[path];
    if (up && (up.state === 'queued' || up.state === 'uploading')) return { state: up.state, id: up.id, progress: up.bytesTotal ? up.bytesDone / up.bytesTotal : 0, waiting: up.state === 'queued' ? plain(up.error) : '' };
    if (up && up.state === 'failed') return { state: 'failed', id: up.id, error: plain(up.error) };
    if (was && !was.changed) return { state: 'done', link: was.link };
    if (cloud.refused && cloud.refused.path === path && !(up && up.state === 'done')) return { state: 'failed', error: cloud.refused.error };
    if (up && up.state === 'done') return { state: 'done', link: up.link };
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
  cloud.view = function (path) { var s = cloud.of(path); if (s.link) window.open(s.link, '_blank', 'noopener'); };

  // the sign-in popup: DimOS's device login (a code to enter at an address), or who is signed in
  function popup() {
    C.openMenu($('cloud-btn'), function (m) {
      m.classList.add('pop'); m.id = 'cloud-pop'; m.style.minWidth = '300px';
      var a = cloud.account || {}, login = a.login || {};
      if (signedIn()) {
        m.appendChild(el('span', 'hd', 'Signed in to Dimensional Cloud'));
        m.appendChild(el('span', 'muted', (a.email || '') + (a.cloudUrl ? ' · ' + a.cloudUrl.replace(/^https?:\/\//, '') : '')));
        var out = el('button', '', 'Sign out of this machine…'); out.type = 'button'; out.dataset.act = 'signout';
        out.addEventListener('click', function () {
          if (out.dataset.sure !== '1') { out.dataset.sure = '1'; out.textContent = 'Press again to sign this machine out'; return; }
          C.closeMenu(); http('DELETE', GW + 'cloud/login').then(refresh);
        });
        m.appendChild(out); return;
      }
      m.appendChild(el('span', 'hd', 'Sign in to Dimensional Cloud'));
      if (login.state === 'pending' && login.code) {
        m.appendChild(el('span', 'muted', 'Open this address on any device and enter the one-time code:'));
        var link = document.createElement('a'); link.href = login.urlComplete || login.url; link.target = '_blank'; link.rel = 'noopener'; link.textContent = login.url; link.className = 'url'; link.id = 'cloud-url'; m.appendChild(link);
        var code = el('div', 'url', login.code); code.id = 'cloud-code'; code.style.fontSize = '20px'; code.style.letterSpacing = '.12em'; code.style.textAlign = 'center'; m.appendChild(code);
        var w = el('span', 'muted', ''); w.innerHTML = '<span class="spin"></span>'; w.appendChild(document.createTextNode('Waiting for you to confirm it there')); m.appendChild(w);
        var cancel = el('button', '', 'Cancel'); cancel.type = 'button'; cancel.dataset.act = 'cancel';
        cancel.addEventListener('click', function () { C.closeMenu(); http('GET', GW + 'cloud/account').then(function (now) { if (/starting|pending/.test((now.login || {}).state || '')) return http('DELETE', GW + 'cloud/login'); }).then(refresh); });   // never a sign-out: only cancels a login in progress
        m.appendChild(cancel);
      } else {
        m.appendChild(el('span', 'muted', login.state === 'starting' ? 'Asking Dimensional Cloud for a one-time code…' : 'You get a one-time code and an address to enter it at. Uploads stay off until you are signed in.'));
        if (login.error || cloud.error) m.appendChild(el('span', 'muted', 'Last attempt: ' + (login.error || cloud.error)));
        if (login.state === 'expired') m.appendChild(el('span', 'muted', 'The last code expired.'));
        var go = el('button', 'btn pri', 'Get a one-time code'); go.type = 'button'; go.dataset.act = 'start'; go.style.justifyContent = 'center'; go.disabled = login.state === 'starting';
        go.addEventListener('click', function () { go.disabled = true; http('POST', GW + 'cloud/login', {}).then(function () { return refresh(); }).then(function () { C.closeMenu(); popup(); follow(); }).catch(function (e) { cloud.error = e.message; C.closeMenu(); popup(); }); });
        m.appendChild(go);
      }
    });
  }
  // while a login is pending, the gateway answers as soon as its state changes
  function follow() {
    var st = ((cloud.account || {}).login || {}).state; if (!/starting|pending/.test(st || '')) return;
    http('GET', GW + 'cloud/account?loginNot=' + st).then(function (a) { cloud.account = a; ui(); if ($('cloud-pop')) { C.closeMenu(); if (!signedIn()) popup(); } follow(); if (signedIn()) refresh(); }).catch(function () { setTimeout(follow, 3000); });
  }
  $('cloud-btn').addEventListener('click', popup);
  $('save-up').addEventListener('click', function () { if (!signedIn() || !tulip.saveEpisode) return; tulip.saveEpisode().then(function (e) { if (e && e.path) cloud.upload(e.path); }); });
  ui(); refresh();
})();
