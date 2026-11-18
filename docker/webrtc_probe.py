#!/usr/bin/env python3
"""Does a browser at THIS machine get the live link (WebRTC) of a Tulipulation container somewhere else?

Opens the app's page in a headless Chromium (the story checks' driver, tests/stories/browser.py) and
reports what the page's connection to Desktop's zenoh-gateway did: the ICE servers Desktop handed out,
the candidates in the gateway's answer, the connection state and the candidate pair in use.

  python docker/webrtc_probe.py http://100.123.173.11:15575 [--wait 25] [--password-env NAME]

Needs `chromium` on PATH and the `websockets` package (any DimOS environment has it).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "stories"))
from browser import Browser  # noqa: E402

HOOK = """
window.__pcs = [];
(() => {
  const Original = window.RTCPeerConnection;
  if (!Original) return;
  function Wrapped(...args) { const pc = new Original(...args); window.__pcs.push({ pc, config: args[0] || null }); return pc; }
  Wrapped.prototype = Original.prototype;
  Object.setPrototypeOf(Wrapped, Original);
  window.RTCPeerConnection = Wrapped;
})();
"""

REPORT = """
(async () => {
  const out = [];
  for (const { pc, config } of window.__pcs) {
    const stats = await pc.getStats();
    const candidates = {};
    stats.forEach(r => { if (r.type === 'local-candidate' || r.type === 'remote-candidate') candidates[r.id] = r; });
    let pair = null, bytes = 0;
    stats.forEach(r => {
      if (r.type === 'candidate-pair' && r.nominated && r.state === 'succeeded') {
        const l = candidates[r.localCandidateId] || {}, m = candidates[r.remoteCandidateId] || {};
        pair = { browser: `${l.candidateType} ${l.protocol} ${l.address || ''}:${l.port || ''}`, gateway: `${m.candidateType} ${m.protocol} ${m.address || ''}:${m.port || ''}` };
        bytes = r.bytesReceived;
      }
    });
    const lines = sdp => (sdp || '').split(/\\r?\\n/).filter(line => line.startsWith('a=candidate')).map(line => line.split(' ').slice(2, 8).join(' '));
    out.push({
      connection: pc.connectionState, ice: pc.iceConnectionState,
      ice_servers: (config && config.iceServers || []).map(s => [].concat(s.urls).join(',')),
      policy: config && config.iceTransportPolicy || 'all',
      gateway_candidates: lines(pc.remoteDescription && pc.remoteDescription.sdp),
      browser_candidates: lines(pc.localDescription && pc.localDescription.sdp),
      pair, bytes_received: bytes,
    });
  }
  return out;
})()
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("base", help="Desktop's address as the browser reaches it, e.g. http://100.123.173.11:15575")
    parser.add_argument("--wait", type=float, default=25, help="seconds to give the connection")
    parser.add_argument("--password-env", help="name of an environment variable that holds Desktop's password")
    parser.add_argument("--port", type=int, default=9377, help="Chromium's debugging port on this machine")
    args = parser.parse_args()
    base = args.base.rstrip("/")
    with Browser.launch(args.port) as browser:
        page = browser.open("about:blank", 1200, 800)
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": HOOK})
        if args.password_env:
            page.goto(f"{base}/healthz")
            time.sleep(1)
            body = json.dumps({"password": os.environ[args.password_env]})
            status = page.js(f"fetch('/api/auth/login', {{method: 'POST', headers: {{'content-type': 'application/json'}}, body: {json.dumps(body)}}}).then(r => r.status)")
            print(f"login: HTTP {status}")
        page.goto(f"{base}/apps/tulipulation/")
        end = time.time() + args.wait
        report = []
        while time.time() < end:
            time.sleep(1)
            try:
                report = page.js(REPORT) or []
            except RuntimeError:
                continue
            if any(entry["connection"] == "connected" for entry in report):
                time.sleep(2)
                report = page.js(REPORT) or []
                break
        page_ok = page.js("!!window.tulip && !!window.tulipBus")
        print(json.dumps({"page_loaded": bool(page_ok), "connections": report}, indent=1))
        return 0 if any(entry["connection"] == "connected" for entry in report) else 1


if __name__ == "__main__":
    sys.exit(main())
