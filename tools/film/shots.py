"""The first three playbook pieces, recorded from the live page (the real OpenYAM connected and at rest; nothing here
moves it: the planner only evaluates and plans).

    02a  the app with just two panels: the 3D arm and the wrist camera
    02b  the 3D view alone, the camera's picture in its field of view, a slow orbit
    03a  Teleop and Poses appear; the planner's target dragged out in front; Plan; the plan previewed on the ghost

python shots.py 02a [02b 03a]"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

from scipy.spatial.transform import Rotation, Slerp

sys.path.insert(0, str(Path(__file__).parent))
from film import FPS, SCALE, Film, Page, encode  # noqa: E402

OUT = Path.home() / "dimos/dim-playground/film-playbook"   # outside the repo: gigabytes of ProRes
R_02B = 0.85   # the 3D camera's distance from the picture in 02b (m)
DROP = ["perception", "teleop", "motors", "recs", "agent", "poses"]

HIDE_GRASPS = """(function(){var w=tulip.world(), n=0; w.world.children.forEach(function(c){var t=false; c.traverse(function(o){if(o.geometry&&o.geometry.type==='TorusGeometry')t=true;}); if(t){c.visible=false;n++;}}); return n;})()"""

# the wrist camera's picture on the far end of its frustum in the 3D view (made here, for the film: the app draws the
# frustum's lines only). The frustum is 4:3; the 16:9 picture is cropped at its sides to fill it.
PICTURE = """(function(){
  var w = tulip.world(), T = THREE, v = w.views[0]; if (!v || !v.rig) return 'no frustum';
  if (window.__pic) return 'already';
  var src = document.getElementById('camcv0'), cv = document.createElement('canvas'); cv.width = src.width; cv.height = src.height;
  var tex = new T.CanvasTexture(cv); tex.encoding = T.sRGBEncoding; tex.repeat.set(0.75, 1); tex.offset.set(0.125, 0);
  var d = 0.22, hh = Math.tan(T.MathUtils.degToRad(30)) * d, hw = hh * 4 / 3;
  var m = new T.Mesh(new T.PlaneGeometry(2 * hw, 2 * hh), new T.MeshBasicMaterial({ map: tex, side: T.DoubleSide, toneMapped: false, transparent: true, opacity: 0.96, depthWrite: false }));
  m.position.z = -d; m.renderOrder = 3; w.layer(m, w.MAINONLY); v.rig.add(m);
  function copy() { if (src.width) { if (cv.width !== src.width) { cv.width = src.width; cv.height = src.height; } cv.getContext('2d').drawImage(src, 0, 0); tex.needsUpdate = true; } }
  copy(); w.hooks.push(copy); window.__pic = m; return 'ok';
})()"""


def drag_mouse(page: Page, x0: float, y0: float, x1: float, y1: float, steps: int = 14) -> None:
    page.mouse("mouseMoved", x0, y0)
    page.mouse("mousePressed", x0, y0, button="left", clickCount=1, buttons=1)
    for i in range(1, steps + 1):
        page.mouse("mouseMoved", x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps, button="left", buttons=1)
        page.sleep(0.03)
    page.mouse("mouseReleased", x1, y1, button="left", clickCount=1)
    page.mouse("mouseMoved", 4, 1076)   # the pointer away: a hovered separator stays lit
    page.sleep(0.6)


def common(page: Page) -> None:
    page.until("window.tulip && tulip.ready && tulip.world() && tulip.world().views", 90, "the page ready")
    page.sleep(4)
    page.js(HIDE_GRASPS)
    for pid in DROP:
        page.click(f".panel[data-id={pid}] .ph button[data-act=close]")
        page.sleep(0.25)
    # the camera to the right of the 3D view: its header dragged onto the view's right side, as a person would
    head, view = page.rect(".panel[data-id=cam0] .ph"), page.rect(".panel[data-id=view]")
    drag_mouse(page, head["x"] + 70, head["y"] + head["h"] / 2, view["x"] + view["w"] - 90, view["y"] + view["h"] / 2)
    # the camera's column 720 px wide: the separator between them dragged
    sep = page.rect("#dock .vs")
    drag_mouse(page, sep["x"] + sep["w"] / 2, sep["y"] + sep["h"] / 2, 1920 - 720, sep["y"] + sep["h"] / 2)
    page.sleep(1)
    page.js(HIDE_GRASPS)
    print("dock:", json.dumps(page.js("tulip.dockTree()")))


def rects(page: Page, ids: list[str]) -> dict:
    return page.js("(function(ids){var o={};ids.forEach(function(id){var p=document.querySelector('.panel[data-id='+id+']');if(!p||!p.isConnected)return;var b=p.getBoundingClientRect();if(b.width>0)o[id]=[b.x,b.y,b.width,b.height];});return o;})(" + json.dumps(ids) + ")")


def crops(out: Path, boxes: dict) -> list[str]:
    """Each panel on its own, cut from the same frames (even sizes, at the 2x scale)."""
    made = []
    for pid, (x, y, w, h) in boxes.items():
        X, Y, Wd, Ht = (int(round(v * SCALE)) // 2 * 2 for v in (x, y, w, h))
        name = f"{out.name}-{pid}"
        for codec, ext in ((["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", "-vendor", "apl0"], "mov"),
                           (["-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart"], "mp4")):
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(out / "frames" / "%06d.png"),
                            "-vf", f"crop={Wd}:{Ht}:{X}:{Y}", *codec, str(out / f"{name}.{ext}")], check=True)
        made.append(name)
    return made


def note(out: Path, **info) -> None:
    (out / "about.json").write_text(json.dumps(info, indent=2))
    print(out.name, json.dumps(info)[:600], flush=True)


def shot_02a(page: Page) -> None:
    out = OUT / "02-connect" / "02a-two-panels"
    page.shot(out / "02a-two-panels-still.png")
    with page.clip(out) as c:
        c.hold(6.0)
    boxes = rects(page, ["view", "cam0"])
    made = encode(out)
    note(out, shows="Tulipulation with just two panels open: the 3D view of the real OpenYAM (joint states live) and the "
         "wrist camera (live). The arm at rest.", kind="screen recording, real data", seconds=6.0, fps=FPS,
         size="3840x2160", files=made, panel_crops=crops(out, boxes), panel_boxes_css_px=boxes)


def orbit_frames(page: Page, seconds: float, sweep_deg: float, clip, target, r, az_mid, el) -> None:
    tx, ty, tz = target

    def each(i: int, n: int) -> None:
        s = i / max(1, n - 1)
        e = s * s * (3 - 2 * s)   # smooth start and stop
        az = az_mid + math.radians(sweep_deg) * (e - 0.5)
        page.js(f"(function(){{var w=tulip.world();w.orbit.enableDamping=false;w.orbit.target.set({tx},{ty},{tz});w.cam.position.set({tx}+{r}*Math.cos({el})*Math.cos({az}),{ty}+{r}*Math.sin({el}),{tz}+{r}*Math.cos({el})*Math.sin({az}));w.orbit.update();}})()")

    each(0, 2)
    clip.hold(seconds, each)


def shot_02b(page: Page) -> None:
    out = OUT / "02-connect" / "02b-3d-view-camera-picture"
    print("picture:", page.js(PICTURE))
    page.click(".panel[data-id=view] .ph button[data-act=max]")
    page.sleep(1.5)
    # seen from behind and above the wrist camera, so its picture faces the viewer; the orbit sweeps around that
    apex, centre = page.js("(function(){var T=THREE,a=new T.Vector3(),c=new T.Vector3();tulip.world().views[0].rig.getWorldPosition(a);window.__pic.getWorldPosition(c);return [[a.x,a.y,a.z],[c.x,c.y,c.z]]})()")
    back = [a - c for a, c in zip(apex, centre)]
    n = math.sqrt(sum(v * v for v in back))
    back = [v / n for v in back]
    az_b, el_b = math.atan2(back[2], back[0]), math.asin(back[1])   # the scene is Y-up
    target = [c * 0.7 + a * 0.3 for c, a in zip(centre, apex)]
    el = min(math.radians(75), el_b + math.radians(12))
    az_mid = az_b + math.radians(45)
    print("frustum apex", [round(v, 3) for v in apex], "picture", [round(v, 3) for v in centre], "view az", round(math.degrees(az_mid)), "el", round(math.degrees(el)))
    with page.clip(out) as c:
        orbit_frames(page, 8.0, 30, c, target, R_02B, az_mid, el)
    page.shot(out / "02b-3d-view-camera-picture-still.png")
    made = encode(out)
    note(out, shows="The 3D view alone: the real OpenYAM at rest and the wrist camera's live picture on the far end of its "
         "frustum, seen from behind and above the camera, a slow 30 degree orbit. The picture on the frustum is drawn for "
         "the film (the app draws the frustum's lines).", kind="screen recording, real data", seconds=8.0, fps=FPS,
         size="3840x2160", files=made)


def open_panel(page: Page, title: str) -> None:
    """Through the page's own Panels menu, opened and closed between two frames (the film never shows the menu)."""
    page.js("(function(){var b=Array.from(document.querySelectorAll('button')).find(function(b){return b.textContent.trim()==='Panels'});b.click();})()")
    page.sleep(0.3)
    ok = page.js("(function(t){var m=Array.from(document.querySelectorAll('[role=menu] *, .menu *')).find(function(e){return e.children.length<3&&e.textContent.trim().indexOf(t)===0&&(e.tagName==='BUTTON'||e.getAttribute('role')==='menuitem'||e.onclick)});if(!m)return false;m.click();return true;})(" + json.dumps(title) + ")")
    if not ok:
        raise LookupError(f"no {title!r} in the Panels menu")
    page.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
    page.sleep(0.3)


def right_seps(page: Page) -> list:
    """The horizontal separators of the right column (camera, Teleop, Poses), top first."""
    return page.js("(function(){var c=document.querySelector('.panel[data-id=cam0]').getBoundingClientRect();return Array.from(document.querySelectorAll('#dock .hs')).map(function(e){var b=e.getBoundingClientRect();return [b.x+b.width/2,b.y+b.height/2,b.width]}).filter(function(v){return v[0]>c.x&&v[0]<c.x+c.width}).sort(function(a,b){return a[1]-b[1]})})()")


def set_sep(page: Page, k: int, y: float) -> None:
    seps = right_seps(page)
    if len(seps) > k:
        x, y0, _ = seps[k]
        drag_mouse(page, x, y0, x, y)


def planner_heights(page: Page) -> tuple[float, float]:
    """Measured before filming: the camera panel at its picture's height, Teleop down to the Planner tab's Plan,
    Preview and Execute buttons (a clipped Plan button got a click meant for it onto the Poses panel)."""
    open_panel(page, "Teleop")
    open_panel(page, "Poses")
    page.click(".panel[data-id=teleop] [data-tab=gz]")
    page.sleep(1)
    m = page.js("""(function(){var cam=document.querySelector('.panel[data-id=cam0]'),cb=cam.getBoundingClientRect(),head=cam.querySelector('.ph').getBoundingClientRect().height;
      var t=document.querySelector('.panel[data-id=teleop]'),tb=t.getBoundingClientRect(),btn=t.querySelector('.pbtns').getBoundingClientRect();
      var sc=t.querySelector('.pbody,.body,[class*=body]');var off=sc?sc.scrollTop:0;
      return {camTop:cb.y,camH:head+cb.width*9/16,teleopH:btn.bottom+off-tb.y+12}})()""")
    page.click(".panel[data-id=teleop] [data-tab=kb]")
    for pid in ("teleop", "poses"):
        page.click(f".panel[data-id={pid}] .ph button[data-act=close]")
        page.sleep(0.3)
    print("heights:", m)
    y1 = m["camTop"] + m["camH"]
    return y1, y1 + 6 + m["teleopH"]


def shot_03a(page: Page) -> None:
    out = OUT / "03-teleop" / "03a-planner-drag-and-plan"
    target_p = [0.36, 0.0, 0.26]
    target_q = (Rotation.from_euler("y", -60, degrees=True) * Rotation.from_euler("x", 180, degrees=True)).as_quat().tolist()
    y1, y2 = planner_heights(page)
    with page.clip(out) as c:
        c.hold(1.0)
        open_panel(page, "Teleop")
        set_sep(page, 0, y1)
        c.hold(0.8)
        open_panel(page, "Poses")
        set_sep(page, 0, y1)   # opening Poses shares the column again: the camera first, then Teleop
        set_sep(page, 1, y2)
        print("right column after Poses:", right_seps(page))
        page.js("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
        c.hold(1.0)
        page.click(".panel[data-id=teleop] [data-tab=gz]")
        c.hold(1.2)
        pose = page.js("tulip.planner.handlePose()")   # on the gripper once the Planner tab is open
        print("handle at the gripper:", pose)
        p0, q0 = pose["position"], pose["orientation"]
        if max(abs(v) for v in p0) < 0.01:
            raise SystemExit("the planner's handle is not on the gripper: nothing to drag from")
        slerp = Slerp([0, 1], Rotation.from_quat([q0, target_q]))

        def drag(i: int, n: int) -> None:
            s = (i + 1) / n
            e = s * s * (3 - 2 * s)
            p = [a + (b - a) * e for a, b in zip(p0, target_p)]
            q = slerp([e]).as_quat()[0].tolist()
            page.js(f"tulip.planner.setHandle({json.dumps({'position': p, 'orientation': q})})")

        c.hold(2.5, drag)
        c.hold(1.2)
        page.until("!document.getElementById('pl-plan').disabled", 20, "the target feasible")
        page.click("#pl-plan")
        page.js("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
        page.until("document.getElementById('pl-state').textContent !== 'Planning'", 30, "the plan")
        c.hold(2.5)
        print("after Plan:", page.js("[document.getElementById('pl-state').textContent, document.getElementById('pl-preview').disabled]"))
        if not page.js("document.getElementById('pl-preview').disabled"):
            page.click("#pl-preview")
        c.hold(4.0)
    print("planner:", page.js("[document.getElementById('pl-state').textContent, document.getElementById('pl-feas').textContent]"))
    boxes = rects(page, ["view", "cam0", "teleop", "poses"])
    made = encode(out)
    note(out, shows="Teleop and Poses panels appear (the page's own Panels menu, not shown). The Planner tab: its target "
         "is moved out in front of the arm (the ghost arm follows, blue when reachable), Plan, then Preview plays the plan "
         "on the ghost. Execute is not pressed: the real arm does not move. No mouse pointer is drawn (headless).",
         kind="screen recording, real data", fps=FPS, size="3840x2160", files=made, panel_crops=crops(out, boxes),
         panel_boxes_css_px=boxes, target={"position": target_p, "orientation_xyzw": target_q})


if __name__ == "__main__":
    which = sys.argv[1:] or ["02a", "02b", "03a"]
    with Film.launch() as f:
        page = f.open()
        common(page)
        for s in which:
            {"02a": shot_02a, "02b": shot_02b, "03a": shot_03a}[s](page)
            if s == "02b":   # back to the two panels for what follows, the view as the app frames it
                page.click(".panel[data-id=view] .ph button[data-act=max]")
                page.sleep(1)
                page.click("#view-reset")
                page.sleep(1)
        print("console:", page.console[-6:])
