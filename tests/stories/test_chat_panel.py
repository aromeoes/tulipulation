"""The Agent panel's chat on a stand-in (no DimOS, no model, no cost): the status line under the messages shows what
the agent is doing, for how long and the provider's token counts; every finished turn's figures stay under its last
message; Stop makes waiting tools answer; a quiet wallpaper of the Dimensional symbol lies behind the messages and
never behind words; in Camera only the panel carries no notice."""

from __future__ import annotations

import json
import math
import re

import pytest

from test_home import BENCH_MODULES, SHOTS as HOME_SHOTS, arrive, chrome, stand  # noqa: F401  (fixtures)

SHOTS = HOME_SHOTS.parent / "chat"
AGENT = [
    {"id": "agentchat", "class": "AgentChat", "rpcs": [{"name": n} for n in ("tulip_agent_status", "chat_since", "say", "set_look_for", "look_for")]},
    {"id": "agent", "class": "Agent", "rpcs": []},
    {"id": "objectsceneregistrationmodule", "class": "ObjectSceneRegistrationModule", "rpcs": [{"name": n} for n in ("try_words", "describe", "tried", "tester_status", "give_up", "get_detected_objects")]},
]
SESSION = {"in": 0, "out": 0, "cached": 0, "model_calls": 0, "unknown_calls": 0, "tools": 0, "tools_in": 0, "tools_out": 0, "turns": 0}
# one finished turn, with the figures of test_turns.py (three replies of the model: 3412+3688+3790 in, 58+21+74 out)
TURN = {"n": 1, "seconds": 6.5, "in": 10890, "out": 153, "cached": 10112, "model_calls": 3, "unknown_calls": 0, "tools": 3, "failed_tools": 0, "tools_in": 0, "tools_out": 0}
# who answered, as the module's results name them (answered.py)
BY_DESCRIPTION, BY_DETECTION = "Moondream", "Perception module · Moondream + EdgeTAM"
TALK = [
    {"n": 0, "kind": "human", "text": "What do you see?"},
    {"n": 1, "kind": "call", "text": "detect", "tool": "detect", "args": {"prompts": ["power bank", "red box"]}},
    {"n": 2, "kind": "call", "text": "describe_picture", "tool": "describe_picture", "args": {}},
    {"n": 3, "kind": "result", "text": "Detected 2 object(s):\n  - power bank (object_id='a637')\n  - red box (object_id='ca7b')", "tool": "detect", "by": BY_DETECTION, "kind_of": "detection", "counted": "1 power bank, 1 red box"},
    {"n": 4, "kind": "result", "text": "The items on the table include a black power adapter, a red rectangular case and a black device with a USB port.", "tool": "describe_picture", "by": BY_DESCRIPTION, "kind_of": "description"},
    {"n": 5, "kind": "ai", "text": "Picture: a black power adapter, a red rectangular case and several black devices on a white desk.\n\nDetector: it found 1 power bank and 1 red box.", "usage": {"in": 3790, "out": 74, "cached": 3584}, "turn": 1,
     "parts": [{"kind": "description", "by": BY_DESCRIPTION, "text": "a black power adapter, a red rectangular case and several black devices on a white desk."}, {"kind": "detection", "by": BY_DETECTION, "text": "it found 1 power bank and 1 red box."}]},
]


def open_chat(chrome, stand, entries: list[dict], status: dict, ended: list[dict], modules: list[dict] | None = None, width: int = 1440, height: int = 900, mode: str = "sim"):
    made = stand.projects(1)
    stand.modules([*BENCH_MODULES, *AGENT, *(modules or [])])
    stand.rpc("mujocosimmodule", "scene_things", {"things": {}, "words": ["red box"], "running": True})
    stand.rpc("agentchat", "tulip_agent_status", {"idle": not status["working"]})
    first = {"entries": entries, "idle": not status["working"], "count": len(entries), "status": status, "ended": ended}
    stand.rpc("agentchat", "chat_since", results=[first, {**first, "entries": []}])
    stand.rpc("objectsceneregistrationmodule", "give_up", {"doing": "detect", "for_s": 12.0, "waiting": []})
    stand.says(running=made[0]["id"], mode=mode, since_s=60)
    page = arrive(chrome, stand, width, height)
    page.click("#hrun-open")
    page.wait_js("tulip.ready && !document.getElementById('chat').hidden", 40, "the project with its chat")
    page.wait_js(f"document.querySelectorAll('#chat .msg, #chat .call').length >= {len(entries)}", 10, "the conversation")
    page.pump(0.8)
    return page


def line(page) -> dict:
    return page.js("(() => { const l = document.getElementById('agent-line'); return {shown: !l.hidden, state: l.dataset.state, doing: document.getElementById('agent-doing').textContent, figures: document.getElementById('agent-fig').textContent, title: l.title, stop: !document.getElementById('agent-stop').hidden, below: l.getBoundingClientRect().top >= document.getElementById('chat').getBoundingClientRect().bottom - 1, above: l.getBoundingClientRect().bottom <= document.getElementById('say').getBoundingClientRect().top + 1} })()")


def test_a_finished_turn_shows_the_providers_figures_under_the_chat_and_under_its_message(chrome, stand):
    SHOTS.mkdir(parents=True, exist_ok=True)
    status = {"working": False, "doing": None, "turn": None, "last": TURN, "session": {**SESSION, "in": 10890, "out": 153, "cached": 10112, "model_calls": 3, "tools": 3, "turns": 1}}
    page = open_chat(chrome, stand, TALK, status, [TURN])
    try:
        said = line(page)
        assert said["shown"] and said["below"] and said["above"], f"the line is not between the messages and the field: {said}"
        assert said["state"] == "idle" and said["doing"] == "Last turn" and not said["stop"], said
        # exactly the provider's numbers of that turn, nothing rounded away or added
        # one compact line when idle: the time, the tokens as one number, the tool calls; the breakdown in its tooltip
        assert said["figures"] == "6.5 s · 11,043 tokens · 3 tool calls", said["figures"]
        assert "Last turn: 6.5 s · 10,890 in (10,112 cached) / 153 out tokens · 3 tool calls." in said["title"], said["title"]
        assert "10,890 in, 153 out" in said["title"] and "11,043 tokens in 1 turn" in said["title"] and "Counted by the model provider" in said["title"], said["title"]
        one_line = page.js("(() => { const l = document.getElementById('agent-line'); return [Math.round(l.getBoundingClientRect().height), document.getElementById('agent-fig').getBoundingClientRect().height < 20] })()")
        assert one_line[0] <= 30 and one_line[1], f"the idle line takes {one_line[0]} px"
        assert "$" not in said["figures"] + said["title"] and "USD" not in said["title"], "no money is shown"
        # the two parts of the answer stand under who answered them, as the tools' results named them: the words the
        # agent wrote in their place ("Picture:", "Detector:") are not shown, and the tools' own blocks say the same names
        parts = page.js("[...document.querySelectorAll('#chat .msg.ai .mpart')].map(p => [p.dataset.kind, p.querySelector('.byl').textContent, p.querySelector('.mtxt').textContent])")
        assert parts == [["description", BY_DESCRIPTION, "a black power adapter, a red rectangular case and several black devices on a white desk."], ["detection", BY_DETECTION, "it found 1 power bank and 1 red box."]], parts
        said_text = page.js("document.querySelector('#chat .msg.ai').textContent")
        assert "Picture:" not in said_text and "Detector:" not in said_text, said_text
        results = page.js("[...document.querySelectorAll('#chat .call.res')].map(r => [r.dataset.tool, r.dataset.by, r.querySelector('.byl') && r.querySelector('.byl').textContent])")
        assert results == [["detect", BY_DETECTION, BY_DETECTION], ["describe_picture", BY_DESCRIPTION, BY_DESCRIPTION]], results
        # the same figures stay under the turn's last message
        under = page.js("[...document.querySelectorAll('#chat .msg.ai .mfig')].map(f => f.textContent)")
        assert under == ["6.5 s · 10,890 in (10,112 cached) / 153 out tokens · 3 tool calls"], under
        # the chips are one row that scrolls sideways
        chips = page.js("(() => { const s = document.getElementById('sugg'), tops = new Set([...s.querySelectorAll('.chip')].map(c => Math.round(c.getBoundingClientRect().top))); return {rows: tops.size, h: Math.round(s.getBoundingClientRect().height), scrolls: s.scrollWidth > s.clientWidth} })()")
        assert chips["rows"] == 1 and chips["h"] <= 44, chips
        # the newest message is in view (the line under the chat took its room after the messages were drawn)
        assert page.js("(() => { const c = document.getElementById('chat'); return c.scrollHeight - c.scrollTop - c.clientHeight })()") < 4, "the chat is not at its end"
        page.shot(SHOTS / "chat-short.png")
        page.shot(SHOTS / "wallpaper-30deg-short.png")
        # maximised: the same line, the wallpaper behind the messages only
        page.click('#dock .panel[data-id="agent"] [data-act="max"]')
        page.pump(0.5)
        assert line(page)["figures"] == said["figures"]
        page.shot(SHOTS / "chat-short-maximised.png")
        page.shot(SHOTS / "wallpaper-30deg-short-maximised.png")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


@pytest.mark.parametrize("size, least", [((1500, 950), 380), ((1280, 720), 220)])
def test_the_chat_has_room_in_the_default_layout(chrome, stand, size, least):
    """The messages get the Agent panel's height: the line under them is one line when idle, the chips one row."""
    status = {"working": False, "doing": None, "turn": None, "last": TURN, "session": {**SESSION, "in": 10890, "out": 153, "cached": 10112, "model_calls": 3, "tools": 3, "turns": 1}}
    page = open_chat(chrome, stand, TALK, status, [TURN], width=size[0], height=size[1])
    try:
        room = page.js("(() => { const box = id => document.getElementById(id).getBoundingClientRect(); const c = box('chat'), s = box('say'), g = box('sugg'), l = box('agent-line'), p = document.querySelector('#dock .panel[data-id=agent]').getBoundingClientRect(); return {chat: Math.round(c.height), panel: Math.round(p.height), line: Math.round(l.height), chips: Math.round(g.height), field_in_view: s.bottom <= innerHeight && s.bottom <= p.bottom + 1, others: ['perception', 'poses'].map(id => Math.round(document.querySelector('#dock .panel[data-id=' + id + ']').getBoundingClientRect().height))} })()")
        assert room["chat"] >= least and room["line"] <= 30 and room["chips"] <= 44 and room["field_in_view"], f"at {size[0]}x{size[1]}: {room}"
        assert min(room["others"]) >= 70, f"a panel beside the chat has no room left: {room}"
        page.shot(SHOTS / f"chat-default-{size[0]}x{size[1]}.png")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_while_it_works_the_line_says_what_it_is_doing_and_stop_ends_the_waiting(chrome, stand):
    doing = {"what": "tool", "tool": "detect", "for_s": 12.0, "more": 1, "tools": ["describe_picture", "detect"]}
    turn = {"n": 1, "seconds": 14.0, "in": 3412, "out": 58, "cached": 3200, "model_calls": 1, "unknown_calls": 0, "tools": 2, "failed_tools": 0, "tools_in": 0, "tools_out": 0}
    status = {"working": True, "doing": doing, "turn": turn, "last": None, "session": dict(SESSION)}
    page = open_chat(chrome, stand, TALK[:3], status, [])
    try:
        said = line(page)
        assert said["state"] == "working" and re.fullmatch(r"Calling detect and 1 more · 0:1[2-9]", said["doing"]), said
        assert re.fullmatch(r"turn 0:1[4-9] · 3,412 in \(3,200 cached\) / 58 out tokens", said["figures"]), said["figures"]
        # (the stand-in answers the same 12 s at every poll, so the clocks cannot be seen running here: they add the time
        # since the last answer, and the live check sees them count)
        page.shot(SHOTS / "chat-working.png")
        # a tool that has been out for a while can be given up: the tools answer and the turn ends
        assert said["stop"]
        page.click("#agent-stop")
        page.pump(0.6)
        assert any(c["module"] == "objectsceneregistrationmodule" and c["name"] == "give_up" for c in stand.calls()), stand.calls()[-4:]
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_thinking_a_reply_without_counts_and_tokens_inside_a_tool(chrome, stand):
    doing = {"what": "thinking", "tool": None, "for_s": 2.0, "more": 0, "tools": []}
    turn = {"n": 2, "seconds": 2.0, "in": 0, "out": 0, "cached": 0, "model_calls": 0, "unknown_calls": 0, "tools": 0, "failed_tools": 0, "tools_in": 0, "tools_out": 0}
    last = {**TURN, "unknown_calls": 1, "tools_in": 812, "tools_out": 64, "failed_tools": 1}
    status = {"working": True, "doing": doing, "turn": turn, "last": last, "session": {**SESSION, "turns": 1}}
    page = open_chat(chrome, stand, [*TALK, {"n": 6, "kind": "human", "text": "And now?"}], status, [last])
    try:
        said = line(page)
        assert said["state"] == "working" and said["doing"] == "Thinking" and not said["stop"], said
        assert re.fullmatch(r"turn 0:0[2-5] · 0 in / 0 out tokens", said["figures"]), said["figures"]
        # the earlier turn's message: what a tool spent itself, what is not counted, what failed
        under = page.js("[...document.querySelectorAll('#chat .msg.ai .mfig')].map(f => f.textContent)")
        assert under == ["6.5 s · 10,890 in (10,112 cached) / 153 out + 876 inside tools · 1 reply not counted tokens · 3 tool calls (1 failed)"], under
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_the_wallpaper_is_the_symbol_quiet_and_never_behind_words(chrome, stand):
    long_talk = []
    for k in range(14):
        base = k * 6
        long_talk += [{**e, "n": base + e["n"], **({"turn": k + 1} if e["kind"] == "ai" else {})} for e in TALK]
    status = {"working": False, "doing": None, "turn": None, "last": {**TURN, "n": 14}, "session": {**SESSION, "in": 10890 * 14, "out": 153 * 14, "turns": 14}}
    page = open_chat(chrome, stand, long_talk, status, [{**TURN, "n": k + 1} for k in range(14)])
    try:
        look = page.js("(() => { const p = document.querySelector('#dock .panel[data-id=agent]'), layer = getComputedStyle(p, '::before'), c = document.getElementById('chat'); const solid = e => { const m = getComputedStyle(e).backgroundColor.match(/rgba?\\(([^)]+)\\)/)[1].split(',').map(Number); return m.length === 3 || m[3] === 1 }; const all = sel => [...document.querySelectorAll(sel)].every(solid); return {image: layer.backgroundImage, size: layer.backgroundSize, repeat: layer.backgroundRepeat, turn: layer.transform, ground: layer.backgroundColor, angle: getComputedStyle(p).getPropertyValue('--wall-angle').trim(), step: getComputedStyle(p).getPropertyValue('--wall-step').trim(), chat_clear: !solid(c), bubbles: all('#chat .msg'), calls: all('#chat .call'), others: [...p.children].filter(e => e !== c && getComputedStyle(e).display !== 'none').map(e => [e.id || e.className, solid(e)]), scrolls: c.scrollHeight > c.clientHeight + 200, children: c.children.length} })()")
        assert "assets/chat-wallpaper.svg" in look["image"] and look["repeat"] == "repeat", look
        # the angle and the spacing are two variables on the panel: the next adjustment is one line
        assert look["angle"] == "30deg" and look["step"].endswith("px"), look
        step = float(look["step"][:-2])
        width, height = (float(v[:-2]) for v in look["size"].split())
        assert abs(width - step) < 0.01 and abs(height - step * 1.4375) < 0.05, f"the tile is not one step by two of C2's rows: {look['size']}"
        assert step == 64, f"C2's spacing is a step of 64 px: {step}"
        # every mark is turned 30 degrees clockwise (the layer is turned; on screen y points down, so a positive angle is clockwise)
        a, b = (float(v) for v in re.match(r"matrix\(([-\d.e]+), ([-\d.e]+)", look["turn"]).groups())
        assert abs(math.degrees(math.atan2(b, a)) - 30.0) < 0.01, look["turn"]
        # the ground is Bone, as C2's (the owner's choice of 2026-11-23: C2's ground and pattern, B0's tilt)
        assert look["ground"] == "rgb(242, 241, 238)", look["ground"]
        # only the message area lets it through; words never stand on it
        assert look["chat_clear"] and look["bubbles"] and look["calls"], look
        assert look["others"] and all(solid for _, solid in look["others"]), f"a part of the panel beside the messages lets the wallpaper through: {look['others']}"
        assert look["scrolls"] and look["children"] == len(long_talk), "one tiled image: the chat holds the messages and nothing else"
        # the tile: the supplied artwork's own shapes, upright and evenly scaled, twice, with clear space, at 5 % of ink
        tile = page.js("fetch('assets/chat-wallpaper.svg').then(r => r.text())")
        art = page.js("fetch('assets/dimensional-symbol.svg').then(r => r.text())")
        shapes = "".join(part.strip() for part in art.splitlines() if part.strip().startswith(("<path", "<rect")))
        assert shapes in tile and tile.count("<use ") == 2 and 'fill-opacity="0.07"' in tile, "the tile is not the supplied symbol as it is, in Ink at 7 %"
        scales = re.findall(r"scale\(([\d.]+)\)", tile)
        assert len(scales) == 2 and scales[0] == scales[1] and "rotate" not in tile and "skew" not in tile and "matrix" not in tile, "the symbol is distorted in the tile"
        mark_px = float(scales[0]) * 154.909 * step / 64.0
        assert abs(mark_px - 28) < 0.1, f"the mark is {mark_px:.1f} px wide on a step of {step:.0f} px: C2's is 28"
        page.js("document.getElementById('chat').scrollTop = 1e6")
        page.pump(0.4)
        page.shot(SHOTS / "chat-long.png")
        page.shot(SHOTS / "wallpaper-30deg-long.png")
        page.click('#dock .panel[data-id="agent"] [data-act="max"]')
        page.pump(0.5)
        page.shot(SHOTS / "chat-long-maximised.png")
        page.shot(SHOTS / "wallpaper-30deg-long-maximised.png")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_an_empty_chat_and_camera_only_without_a_notice(chrome, stand):
    camera_only = [{"id": "mockjointconnection", "class": "MockJointConnection", "rpcs": []}, {"id": "oakcamera", "class": "OakCamera", "rpcs": [{"name": "oak_status"}]}]
    status = {"working": False, "doing": None, "turn": None, "last": None, "session": dict(SESSION)}
    page = open_chat(chrome, stand, [], status, [], modules=camera_only, mode="camera")
    try:
        seen = page.js("({only: tulip.cameraOnly, band: document.getElementById('band-what').textContent, notice: !document.getElementById('calib-need').hidden, text: document.getElementById('calib-need-txt').textContent, chat: !document.getElementById('chat').hidden, chips: [...document.querySelectorAll('#sugg .chip')].map(c => [c.textContent, c.disabled]), key: !document.getElementById('keyask').hidden})")
        assert seen["only"] and seen["band"] == "CAMERA ONLY" and seen["chat"] and not seen["key"], seen
        assert not seen["notice"], f"the Agent panel shows a notice in Camera only: {seen['text']}"
        assert "No arm is connected in this mode" not in page.js("document.querySelector('#dock .panel[data-id=agent]').textContent")
        said = line(page)
        assert said["shown"] and said["doing"] == "Idle" and said["figures"] == "", said
        page.shot(SHOTS / "chat-empty-camera-only.png")
        page.shot(SHOTS / "wallpaper-30deg-empty.png")
        page.click('#dock .panel[data-id=agent] [data-act="max"]')
        page.pump(0.5)
        page.shot(SHOTS / "wallpaper-30deg-empty-maximised.png")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


SHOT_DIR = SHOTS


def chosen(page, name: str) -> None:
    page.shot(SHOT_DIR / f"chosen-{name}.png")


def colours(page) -> dict:
    return page.js("""(() => { const rows = [...document.querySelectorAll('#chat .arow')], css = e => getComputedStyle(e);
      return {rows: rows.map(r => ({thinking: r.classList.contains('thinking'), mark: css(r.querySelector('.ava')).color, text: css(r.querySelector('.msg.ai')).color, fig: r.querySelector('.mfig') ? css(r.querySelector('.mfig')).color : null, what: (r.querySelector('.what') || {}).textContent || null, secs: (r.querySelector('.secs') || {}).textContent || null, last: r === document.getElementById('chat').lastElementChild, side: r.getBoundingClientRect().left - document.getElementById('chat').getBoundingClientRect().left})),
        mine: [...document.querySelectorAll('#chat .msg.me')].map(m => ({mark: !!m.closest('.arow') || !!m.querySelector('.sym'), ground: css(m).backgroundColor})),
        symbol: (() => { const u = document.querySelector('#chat .ava use'); return u ? u.getAttribute('href') : null })(), muted: getComputedStyle(document.documentElement).getPropertyValue('--muted').trim()} })()""")


COBALT, INK = "rgb(27, 58, 255)", "rgb(26, 26, 26)"


def test_the_chosen_look_thinking_on_the_agents_side_then_the_answer_settles_to_ink(chrome, stand):
    """The look the owner chose on 2026-11-23 (dim-playground/chat-variations, round 2): C2's Bone ground and pattern
    with B0's tilt, the agent's mark beside its answers, and while it works a bubble on its side (T1): three small
    squares, what it is doing, the seconds; mark and words in Cobalt, settling to Ink when the answer lands."""
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    doing = {"what": "tool", "tool": "describe_picture", "for_s": 3.0, "more": 1, "tools": ["describe_picture", "detect"]}
    turn = {"n": 1, "seconds": 5.0, "in": 3412, "out": 58, "cached": 3200, "model_calls": 1, "unknown_calls": 0, "tools": 2, "failed_tools": 0, "tools_in": 0, "tools_out": 0}
    working = {"working": True, "doing": doing, "turn": turn, "last": None, "session": dict(SESSION)}
    page = open_chat(chrome, stand, TALK[:3], working, [])
    try:
        page.wait_js("!!document.querySelector('#chat .arow.thinking')", 5, "the thinking bubble")
        page.pump(1.2)
        now = colours(page)
        think = [r for r in now["rows"] if r["thinking"]]
        assert len(think) == 1 and think[0]["last"] and think[0]["side"] < 20, f"the thinking bubble is not the last thing, on the agent's side: {now['rows']}"
        # (the stand-in answers the same seconds at every poll: the clock adds only the time since the last answer)
        assert think[0]["what"] == "Looking with the camera" and think[0]["secs"] in ("0:03", "0:04", "0:05"), think[0]
        assert think[0]["mark"] == COBALT and think[0]["text"] == COBALT, think[0]
        assert page.js("document.querySelectorAll('#chat .arow.thinking .dots i').length") == 3
        assert all(not m["mark"] for m in now["mine"]) and all(m["ground"] == "rgb(223, 222, 219)" for m in now["mine"]), now["mine"]
        assert now["symbol"] == "#dim-symbol"
        # the line under the chat stays
        assert line(page)["state"] == "working"
        chosen(page, "thinking")
        # the answer lands: in the bubble's place, Cobalt for a moment, settling to Ink; its figures in the panel's grey
        stand.rpc("agentchat", "chat_since", results=[{"entries": TALK[3:], "idle": True, "count": len(TALK), "status": {"working": False, "doing": None, "turn": None, "last": TURN, "session": {**SESSION, "turns": 1, "in": 10890, "out": 153}}, "ended": [TURN]}, {"entries": [], "idle": True, "count": len(TALK), "status": {"working": False, "doing": None, "turn": None, "last": TURN, "session": {**SESSION, "turns": 1, "in": 10890, "out": 153}}, "ended": [TURN]}])
        page.wait_js("!document.querySelector('#chat .arow.thinking') && document.querySelectorAll('#chat .arow').length === 1", 6, "the answer in the bubble's place")
        early = colours(page)["rows"][0]
        page.pump(1.0)
        settled = colours(page)
        answer = settled["rows"][0]
        assert answer["last"] and answer["mark"] == INK and answer["text"] == INK, answer
        assert answer["fig"] and answer["fig"] == page.js("getComputedStyle(document.querySelector('#chat .call')).color") or answer["fig"] == "rgb(94, 94, 94)", answer
        label = page.js("getComputedStyle(document.querySelector('#chat .arow .byl')).boxShadow")
        assert "214, 214, 214" in label, f"the who-answered label's border is not the panel's grey: {label}"
        assert page.js("getComputedStyle(document.querySelector('#chat .arow')).transitionDuration").startswith("0.6"), "no 0.6 s settle"
        chosen(page, "answered")
        page.click('#dock .panel[data-id="agent"] [data-act="max"]')
        page.pump(0.5)
        chosen(page, "maximised")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_the_chosen_look_earlier_answers_are_ink_and_reduced_motion_stands_still(chrome, stand):
    long_talk = []
    for k in range(6):
        long_talk += [{**e, "n": k * 6 + e["n"], **({"turn": k + 1} if e["kind"] == "ai" else {})} for e in TALK]
    status = {"working": False, "doing": None, "turn": None, "last": {**TURN, "n": 6}, "session": {**SESSION, "turns": 6}}
    page = open_chat(chrome, stand, long_talk, status, [{**TURN, "n": k + 1} for k in range(6)])
    try:
        now = colours(page)
        assert len(now["rows"]) == 6 and all(r["mark"] == INK and r["text"] == INK and not r["thinking"] for r in now["rows"]), now["rows"]
        assert len(now["mine"]) == 6 and not any(m["mark"] for m in now["mine"])
        page.js("document.getElementById('chat').scrollTop = 1e6")
        page.pump(0.3)
        chosen(page, "long-chat")
    finally:
        stand.says()
        chrome.close_tab(page.ident)
    # reduced motion: the squares stand still, nothing settles
    page = open_chat(chrome, stand, TALK[:3], {"working": True, "doing": {"what": "thinking", "tool": None, "for_s": 1.0, "more": 0, "tools": []}, "turn": {"n": 1, "seconds": 1.0, "in": 0, "out": 0, "cached": 0, "model_calls": 0, "unknown_calls": 0, "tools": 0, "failed_tools": 0, "tools_in": 0, "tools_out": 0}, "last": None, "session": dict(SESSION)}, [], width=1024, height=720)
    try:
        page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
        page.wait_js("!!document.querySelector('#chat .arow.thinking')", 5)
        page.pump(0.3)
        calm = page.js("({dots: [...document.querySelectorAll('#chat .arow.thinking .dots i')].map(i => getComputedStyle(i).animationName), settle: getComputedStyle(document.querySelector('#chat .arow.thinking')).transitionDuration, what: document.querySelector('#chat .arow.thinking .what').textContent})")
        assert calm["dots"] == ["none", "none", "none"] and calm["settle"] == "0s" and calm["what"] == "Thinking", calm
        page.call("Emulation.setEmulatedMedia", {"features": []})
        chosen(page, "narrow")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_the_chosen_look_running_a_tool_says_its_name(chrome, stand):
    status = {"working": True, "doing": {"what": "arm", "tool": "go_home", "for_s": 2.0, "more": 0, "tools": ["go_home"]}, "turn": {"n": 1, "seconds": 3.0, "in": 100, "out": 10, "cached": 0, "model_calls": 1, "unknown_calls": 0, "tools": 1, "failed_tools": 0, "tools_in": 0, "tools_out": 0}, "last": None, "session": dict(SESSION)}
    page = open_chat(chrome, stand, [{"n": 0, "kind": "human", "text": "Go home"}, {"n": 1, "kind": "call", "text": "go_home", "tool": "go_home", "args": {}}], status, [])
    try:
        page.wait_js("!!document.querySelector('#chat .arow.thinking')", 5)
        assert page.js("document.querySelector('#chat .arow.thinking .what').textContent") == "Running go_home"
    finally:
        stand.says()
        chrome.close_tab(page.ident)
    # empty: no message yet
    page = open_chat(chrome, stand, [], {"working": False, "doing": None, "turn": None, "last": None, "session": dict(SESSION)}, [])
    try:
        assert page.js("document.querySelectorAll('#chat > *').length") == 0
        chosen(page, "empty")
    finally:
        stand.says()
        chrome.close_tab(page.ident)


def test_saved_poses_in_the_chat_going_to_a_pose_and_a_pose_saved_by_the_agent_in_the_panel(chrome, stand):
    """The agent's saved-pose tools in the page: while go_to_saved_pose runs the bubble and the line say where it goes;
    when the agent has saved a pose, the Poses panel reads the project again and shows it."""
    talk = [{"n": 0, "kind": "human", "text": "Go over the bin"}, {"n": 1, "kind": "call", "text": "list_saved_poses", "tool": "list_saved_poses", "args": {}},
            {"n": 2, "kind": "result", "text": "Saved poses of this project:\n- Over the bin: joints [0.1] rad", "tool": "list_saved_poses"},
            {"n": 3, "kind": "call", "text": "go_to_saved_pose", "tool": "go_to_saved_pose", "args": {"name": "over the bin"}}]
    working = {"working": True, "doing": {"what": "arm", "tool": "go_to_saved_pose", "for_s": 1.0, "more": 0, "tools": ["go_to_saved_pose"]},
               "turn": {"n": 1, "seconds": 2.0, "in": 100, "out": 10, "cached": 0, "model_calls": 1, "unknown_calls": 0, "tools": 2, "failed_tools": 0, "tools_in": 0, "tools_out": 0}, "last": None, "session": dict(SESSION)}
    page = open_chat(chrome, stand, talk, working, [])
    try:
        page.wait_js("!!document.querySelector('#chat .arow.thinking')", 5)
        assert page.js("document.querySelector('#chat .arow.thinking .what').textContent") == "Going to ‘over the bin’"
        assert line(page)["doing"].startswith("Going to ‘over the bin’"), line(page)
        assert page.js("tulip.holder().who") == "agent"
        # the agent saves a pose: the panel reads the project again and lists it
        project = page.js("tulip.state().project")
        stand_project = stand.data / "projects" / project / "project.json"
        stored = json.loads(stand_project.read_text())
        stored["poses"] = [*stored.get("poses", []), {"name": "Over the bin", "joints": [0.0] * 6, "joint_names": [f"arm/joint{i}" for i in range(1, 7)]}]
        stand_project.write_text(json.dumps(stored))
        assert not page.js("!!document.querySelector('#pose-list .prow2[data-pose=\"Over the bin\"]')")
        saved = {"n": 4, "kind": "result", "text": "Saved the pose 'Over the bin'; it is in the Poses panel.", "tool": "save_current_pose"}
        stand.rpc("agentchat", "chat_since", results=[{"entries": [saved], "idle": False, "count": 5, "status": working, "ended": []}, {"entries": [], "idle": False, "count": 5, "status": working, "ended": []}])
        page.wait_js("!!document.querySelector('#pose-list .prow2[data-pose=\"Over the bin\"]')", 6, "the pose in the Poses panel")
        # the panel refuses a name that is taken
        if page.js("!!tulip.world() && Object.keys(tulip.live.joints).length > 0"):
            page.js("window.__notes = []; const real = window.fetch; window.fetch = (u, i) => { if (/ui[/]notifications/.test(String(u))) { window.__notes.push(JSON.parse(i.body)); return Promise.resolve(new Response('{}')) } return real(u, i) }")
            page.js("document.getElementById('pose-name').value = 'over the BIN'")
            before = page.js("tulip.ctx.proj.poses.length")
            page.js("document.getElementById('pose-form').requestSubmit()")
            page.pump(0.3)
            assert page.js("tulip.ctx.proj.poses.length") == before, "the panel saved a second pose under a name that is taken"
            assert any("already saved" in n["body"] for n in page.js("window.__notes")), page.js("window.__notes")
        # (the stand-in has no live joints: the panel's refusal is then checked in the live check of this story)
    finally:
        stand.says()
        chrome.close_tab(page.ident)
