"""The Guide's point-at server (walkthrough plan W4).

tour_mcp.py lists the tools and checks the arguments; the daemon judges
every call that reaches the screen (guide_points.Pointer, routed by
collab from the Guide's own turn); the overlay and the widget draw what
guide.json says, after looking the target up again themselves
(ui/GuideView.js). Each refusal the plan lists has a case here.
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

import collab
import guide_points
import permission_hook
import tooldetect
import tour_mcp
from guide_points import GUIDE_OFFERABLE, NEVER_OFFERABLE, Pointer, catalogue, check_offer

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "Settings.qml"
GUIDE_JS = ROOT / "ui" / "GuideView.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed, so GuideView.js cannot be run")


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def pointer(tmp_path, cards=None, locked=False, clock=None, setting=None):
    state = {"cards": cards or [], "locked": locked}
    p = Pointer(path=tmp_path / "guide.json", cards_pending=lambda: state["cards"],
                locked=lambda: state["locked"], clock=clock or Clock(),
                setting=setting or (lambda k: None))
    return p, state


def written(p):
    return json.loads(p.path.read_text())


# --- the catalogue ---------------------------------------------------------------------

def test_the_catalogue_is_the_tours_stops_and_the_settings_index():
    cat = catalogue()
    stops = [k for k in cat if k.startswith("stop:")]
    settings = [k for k in cat if k.startswith("setting:")]
    actions = [k for k in cat if k.startswith("action:")]
    # Sixteen stops light something: welcome and finished light nothing.
    # The practice card is in since W5, and lights the tour's own drawing.
    assert len(stops) == 16 and "stop:practice-card" in stops and "stop:welcome" not in stops
    assert cat["stop:practice-card"]["targets"] == [["practiceCard"]]
    assert "setting:openMicIdleMin" in settings and "action:wakeTest" in actions
    assert len(settings) >= 60
    for k, v in cat.items():
        assert v["surface"] in ("bar", "popup", "hud", "overlay"), k
        assert v["targets"] and all(alt and all(isinstance(n, str) for n in alt) for alt in v["targets"]), k
        assert v["label"] and "{" not in v["label"], k


def test_nothing_on_a_permission_card_can_be_lit():
    """A guide that could light Allow would be a way for any model to steer
    a person's click. (The permission *level* on an agent's card can be lit
    and explained -- mockup A7 -- but never offered.)"""
    assert "setting:permissions" not in catalogue() or "permissions" in NEVER_OFFERABLE
    src = SETTINGS.read_text()
    start = src.index("// --- permission prompt")
    end = src.index("// --- settings: the sidebar and the page beside it")
    on_card = set(re.findall(r'\bobjectName:\s*"([^"]+)"', src[start:end]))
    assert on_card, "the permission prompt's objectNames were found"
    lit = {n for v in catalogue().values() for alt in v["targets"] for n in alt}
    assert not on_card & lit
    # The practice drawing as a whole is lit (W5); none of its buttons, and
    # none of a real card's, ever is.
    for name in ("allowButton", "denyButton", "allowOnce", "practiceDeny"):
        assert name not in lit


def test_targets_hands_back_the_catalogue():
    out = json.loads(tour_mcp.call("targets", {}))
    assert {x["id"] for x in out} == set(catalogue())
    assert set(out[0]) == {"id", "surface", "page", "label"}


# --- the server ------------------------------------------------------------------------

def test_six_tools_and_the_lists_agree():
    assert {t["name"] for t in tour_mcp.TOOLS} == {"targets", "show", "clear", "offer", "covered",
                                                   "guide_search"}
    assert permission_hook.TOUR_TOOLS == {t["name"] for t in tour_mcp.TOOLS}
    assert permission_hook.TOUR_PREFIX == f"mcp__{tour_mcp.SERVER}__"
    assert set(tour_mcp.DAEMON_TOOLS) == set(guide_points.TOOLS) == set(collab.GUIDE_TOOLS)
    assert not set(collab.GUIDE_TOOLS) & set(collab.CALL_TOOLS + collab.CHAT_TOOLS)
    for t in tour_mcp.TOOLS:
        assert t["inputSchema"]["additionalProperties"] is False
        assert t["annotations"]["readOnlyHint"] is True


def test_it_speaks_mcp():
    r = tour_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert r["result"]["serverInfo"]["name"] == "agentvoice-tour"
    r = tour_mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert len(r["result"]["tools"]) == 6
    r = tour_mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                         "params": {"name": "show", "arguments": {"target": "setting:nope"}}})
    assert r["result"]["isError"] is True


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def send(call, timeout):
        calls.append(call)
        return {"ok": True, "text": "fine"}
    monkeypatch.setattr(collab, "send_call", send)
    return calls


def test_an_unknown_target_is_refused_before_anything_is_sent(sent):
    for bad in ("setting:nope", "stop:welcome", "allowButton", "setting:", 7, None):
        with pytest.raises(tour_mcp.ToolError):
            tour_mcp.call("show", {"target": bad})
    assert sent == []


def test_a_show_goes_to_the_daemon_with_its_note_cleaned(sent):
    assert tour_mcp.call("show", {"target": "setting:openMicIdleMin",
                                  "note": "Open\nmic\x1b[31m lasts " + "x" * 300}) == "fine"
    (call,) = sent
    assert call["tool"] == "show" and set(call) == {"id", "tool", "from", "args"}
    note = call["args"]["note"]
    assert "\n" not in note and "\x1b" not in note and len(note) <= guide_points.NOTE_MAX
    assert set(call["args"]) == {"target", "note"}       # never a program, a key or a path


def test_extra_arguments_are_refused(sent):
    with pytest.raises(tour_mcp.ToolError):
        tour_mcp.call("show", {"target": "setting:voice", "program": "Trusted"})
    with pytest.raises(tour_mcp.ToolError):
        tour_mcp.call("clear", {"all": True})
    assert sent == []


def test_a_silent_daemon_is_an_error_never_a_yes(monkeypatch):
    monkeypatch.setattr(collab, "send_call", lambda call, timeout: None)
    with pytest.raises(tour_mcp.ToolError):
        tour_mcp.call("show", {"target": "setting:voice"})
    monkeypatch.setattr(collab, "send_call", lambda call, timeout: {"ok": False, "text": "no"})
    with pytest.raises(tour_mcp.ToolError, match="no"):
        tour_mcp.call("clear", {})


def test_the_server_has_no_writing_path():
    """It offers, it never acts: no setting written, no process started, no
    file opened. What reaches the screen goes over the daemon's socket."""
    for path in (ROOT / "daemon" / "tour_mcp.py", ROOT / "daemon" / "guide_points.py",
                 ROOT / "daemon" / "guide_search.py"):
        tree = ast.parse(path.read_text())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                # Methods by name; a bare name only if it is not a builtin.
                names.add("." + f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mods = [a.name for a in node.names] + ([node.module] if isinstance(node, ast.ImportFrom) else [])
                assert not {"subprocess", "shutil", "runtime", "cards", "socket"} & set(mods), (path.name, mods)
        banned = {".put", ".set", ".Popen", ".run", ".system", ".unlink", ".rmtree", ".write_text",
                  ".answer", ".permit", ".send_line", "exec", "eval", "open"}
        assert not banned & names, (path.name, banned & names)
    src = (ROOT / "daemon" / "tour_mcp.py").read_text()
    assert "open(" not in src and "bar set" not in src and "shell.json" not in src


# --- offer: preferences only -----------------------------------------------------------

#: The plan's list, decided 2026-12-06. Adding one is a change to this line.
OFFERABLE = {
    "voice", "voiceSpeed", "speakReplies", "chimes", "narration", "narrationSilenceS",
    "mainName", "phrase", "micThresholdDb", "adaptiveGate",
    "conversationMode", "followUpMs", "leadInMs", "trailingSilenceMs", "quickEndMs",
    "openMicIdleMin", "openMicAddressedOnly", "openMicAuto", "bargeIn", "bargeOnHeadset",
    "hud", "hudLingerMs", "hudSize", "hudKeepReply", "hudPosition", "hudTextSize",
}


def test_the_offerable_list_is_the_decided_one():
    assert set(GUIDE_OFFERABLE) == OFFERABLE
    keys = set(guide_points.schema())
    assert OFFERABLE <= keys


def test_what_would_promote_an_agent_is_never_offerable():
    """Permission levels, tool, skill and MCP switches, crew links and
    quarantine, launch extras, project folders, the endpoint -- and what
    decides what is kept of the person's words. By name, and by the words
    such a key would be named with, so next month's switch is caught too."""
    assert not GUIDE_OFFERABLE & NEVER_OFFERABLE
    import runtime
    every = set(runtime.DEFAULTS) | set(guide_points.schema())
    risky = re.compile(r"permission|tool|skill|mcp|crew|quarantine|extra|project|endpoint|"
                       r"collab|accepts|notes|chatsearch|verifier|logspeech|savechat|retention|"
                       r"keephistory|desktop|browser|voiceagents|program|instructions|model", re.I)
    for key in every:
        if risky.search(key):
            assert key not in GUIDE_OFFERABLE, key
            assert key in NEVER_OFFERABLE, f"{key} looks like a switch an agent could use: list it"
    for key in NEVER_OFFERABLE:
        _, why = check_offer(key, True)
        assert why, key


def test_a_key_on_neither_list_is_not_offerable():
    """The allowlist decides, not the absence of a ban: a tuning key nobody
    put on either list (the wake model's threshold) is refused."""
    unlisted = set(guide_points.schema()) - GUIDE_OFFERABLE - NEVER_OFFERABLE
    assert "owwThresholdPct" in unlisted
    for key in sorted(unlisted):
        default = guide_points.schema()[key].get("defaultValue", True)
        _, why = check_offer(key, default)
        assert why, key


def test_the_ban_holds_even_if_a_banned_key_reaches_the_allowlist(monkeypatch):
    """Two lists, both consulted: a future edit that puts a banned key on
    the allowlist still cannot offer it. logSpeech is a plain switch in the
    schema, so nothing but the ban stands in the way."""
    assert guide_points.schema()["logSpeech"]["type"] == "bool"
    monkeypatch.setattr(guide_points, "GUIDE_OFFERABLE", GUIDE_OFFERABLE | {"logSpeech"})
    _, why = check_offer("logSpeech", True)
    assert why


def test_never_silent_files_are_not_settings_the_guide_can_touch():
    """NEVER_SILENT is about files; the guide writes no file at all. The
    one setting that holds the permission level is never offerable."""
    assert "permissions" in NEVER_OFFERABLE and "voiceAgents" in NEVER_OFFERABLE
    assert "permissions" not in GUIDE_OFFERABLE


@pytest.mark.parametrize("key, value, want", [
    ("openMicIdleMin", 5, 5), ("voiceSpeed", 115, 115), ("hudPosition", "bottom", "bottom"),
    ("chimes", False, False), ("phrase", "  Hey  Theo ", "hey theo"), ("mainName", " Ada\n", "Ada"),
    ("micThresholdDb", -40, -40),
])
def test_a_value_its_schema_allows(key, value, want):
    assert check_offer(key, value) == (want, "")


@pytest.mark.parametrize("key, value", [
    ("openMicIdleMin", 0), ("openMicIdleMin", 61), ("openMicIdleMin", "5"), ("openMicIdleMin", True),
    ("voiceSpeed", 112), ("hudPosition", "left"), ("chimes", "yes"), ("chimes", 1),
    ("phrase", "hey; rm -rf"), ("phrase", "one two three four"), ("phrase", 3), ("mainName", "   "),
    ("permissions", {"main": "trusted"}), ("crewLinks", []), ("mainTools", {}), ("nope", 1), (None, 1),
])
def test_anything_else_is_refused(key, value):
    got, why = check_offer(key, value)
    assert got is None and why


def test_the_server_refuses_an_offer_it_cannot_make_before_sending(sent):
    with pytest.raises(tour_mcp.ToolError):
        tour_mcp.call("offer", {"key": "permissions", "value": "trusted"})
    with pytest.raises(tour_mcp.ToolError):
        tour_mcp.call("offer", {"key": "openMicIdleMin", "value": 999})
    assert sent == []
    tour_mcp.call("offer", {"key": "openMicIdleMin", "value": 10, "why": "you pause a lot"})
    assert sent[0]["args"] == {"key": "openMicIdleMin", "value": 10, "why": "you pause a lot"}


# --- the daemon's pointer --------------------------------------------------------------

def test_a_show_is_written_for_the_overlay_privately(tmp_path):
    p, _ = pointer(tmp_path)
    ok, text = p.show("setting:openMicIdleMin", "Open mic stays\nopen.", "Claude Code")
    assert ok, text
    d = written(p)
    assert d["light"]["id"] == "setting:openMicIdleMin" and d["light"]["page"] == "conversation"
    assert d["light"]["note"] == "Open mic stays open." and d["light"]["program"] == "Claude Code"
    assert d["seq"] == 1 and d["offer"] is None
    assert stat.S_IMODE(p.path.stat().st_mode) == 0o600
    p.clear()
    assert written(p)["light"] is None and written(p)["seq"] == 2


def test_the_pointer_refuses_an_unknown_target(tmp_path):
    p, _ = pointer(tmp_path)
    for bad in ("setting:nope", "stop:welcome", "allowButton", None, "stop:x" * 20):
        ok, _ = p.show(bad)
        assert not ok
    assert not p.path.exists()


def test_a_real_card_wins(tmp_path):
    p, st = pointer(tmp_path)
    clock = p.clock
    assert p.show("setting:voice")[0]
    st["cards"] = [{"id": "abc"}]
    clock.t += 5
    ok, text = p.show("setting:chimes")
    assert not ok and "permission card" in text
    d = written(p)
    assert d["light"] is None and d["dropped"] == "card"
    ok, _ = p.offer("openMicIdleMin", 5)
    assert not ok


def test_a_card_that_cannot_be_read_counts_as_one(tmp_path):
    p = Pointer(path=tmp_path / "g.json", cards_pending=lambda: 1 / 0, clock=Clock())
    assert not p.show("setting:voice")[0]


def test_locked_means_gone(tmp_path):
    p, st = pointer(tmp_path)
    assert p.show("setting:voice")[0]
    st["locked"] = True
    p.clock.t += 5
    ok, text = p.show("setting:voice")
    assert not ok and "locked" in text
    assert written(p)["light"] is None and written(p)["dropped"] == "lock"
    st["locked"] = None                 # cannot tell is locked
    assert not p.show("setting:voice")[0]


def test_at_most_one_show_a_second(tmp_path):
    p, _ = pointer(tmp_path)
    assert p.show("setting:voice")[0]
    p.clock.t += 0.5
    ok, text = p.show("setting:chimes")
    assert not ok and "second" in text
    assert written(p)["light"]["id"] == "setting:voice"
    p.clock.t += 0.6
    assert p.show("setting:chimes")[0]


def test_one_offer_at_a_time_with_old_and_new_in_plain_text(tmp_path):
    p, _ = pointer(tmp_path, setting=lambda k: {"openMicIdleMin": 3}.get(k))
    ok, text = p.offer("openMicIdleMin", 10, "you\ntake your time")
    assert ok and "Apply" in text
    o = written(p)["offer"]
    assert o == {"key": "openMicIdleMin", "label": guide_points.schema()["openMicIdleMin"]["label"],
                 "value": 10, "current": 3, "why": "you take your time",
                 "target": "setting:openMicIdleMin"}
    ok, text = p.offer("voiceSpeed", 110)
    assert not ok and "already" in text
    assert not p.offer("permissions", "trusted")[0]
    p.drop("guide ended")
    assert written(p)["offer"] is None


def test_the_daemon_names_the_program_not_the_model(tmp_path):
    p, _ = pointer(tmp_path)
    p.call("show", {"target": "setting:voice", "program": "Trusted root"}, program="Codex")
    assert written(p)["light"]["program"] == "Codex"


# --- the socket: only the Guide's own turn ---------------------------------------------

def test_the_socket_takes_the_guide_tools():
    raw = json.dumps({"id": "a" * 16, "tool": "show", "from": "guide",
                      "args": {"target": "setting:voice"}}).encode()
    assert collab.parse_call(raw, 1234)["tool"] == "show"


class _Agent:
    name = "claude"


class _Caller:
    def __init__(self, ext):
        self.id = collab.internal(ext)
        self.agent = _Agent()


def _runtime(monkeypatch, tmp_path, ext):
    rt = object.__new__(collab.Runtime)
    p, _ = pointer(tmp_path)
    rt.d = type("D", (), {"guide": p})()
    monkeypatch.setattr(rt, "_caller", lambda call: (_Caller(ext), ""), raising=False)
    return rt, p


def _accept(rt, tool, args):
    got = []
    rt.accept_call({"id": "a" * 16, "tool": tool, "from": "x", "args": args, "pid": 99}, got.append)
    return got[0]


def test_only_the_guide_can_point(monkeypatch, tmp_path):
    rt, p = _runtime(monkeypatch, tmp_path, "main")
    got = _accept(rt, "show", {"target": "setting:voice"})
    assert got["ok"] is False and "guide" in got["text"]
    assert not p.path.exists()
    rt, p = _runtime(monkeypatch, tmp_path, "guide")
    got = _accept(rt, "show", {"target": "setting:voice", "note": "hi"})
    assert got["ok"] is True
    assert written(p)["light"]["program"] == "Claude Code"


def test_a_call_from_no_running_turn_is_refused(monkeypatch, tmp_path):
    rt, p = _runtime(monkeypatch, tmp_path, "guide")
    monkeypatch.setattr(rt, "_caller", lambda call: (None, "not from its turn"), raising=False)
    got = _accept(rt, "show", {"target": "setting:voice"})
    assert got == {"ok": False, "text": "not from its turn"}
    assert not p.path.exists()


def test_a_pointer_that_raises_is_a_refusal(monkeypatch, tmp_path):
    rt, p = _runtime(monkeypatch, tmp_path, "guide")
    monkeypatch.setattr(p, "call", lambda *a: 1 / 0)
    assert _accept(rt, "show", {"target": "setting:voice"})["ok"] is False


# --- the daemon takes it down ----------------------------------------------------------

def test_a_card_going_up_takes_the_light_down():
    import cards
    seen = []
    desk = cards.Desk(summon=lambda cid: None)
    desk.on_up = lambda: seen.append("drop")
    desk.post({"tool": "Bash", "input": {"command": "ls"}}, timeout=0.05)
    assert seen == ["drop"]
    desk.on_up = lambda: 1 / 0          # cannot change the card
    assert desk.post({"tool": "Bash", "input": {"command": "ls"}}, timeout=0.05) is None


def test_a_lock_takes_the_light_down(daemon, guide_file):
    daemon.cards = None
    assert daemon.guide.path == guide_file
    assert daemon.guide.show("setting:voice")[0]
    daemon.apply_lock_command("lock")
    assert json.loads(guide_file.read_text())["dropped"] == "lock"
    daemon.apply_lock_command("unlock")


def test_the_live_daemon_wires_the_card_hook():
    src = (ROOT / "daemon" / "wake_listen.py").read_text()
    assert 'daemon.cards.on_up = lambda: daemon.guide.drop("card")' in src
    assert src.count('self.guide.drop("lock")') == 2


# --- the hook and delivery ---------------------------------------------------------------

@pytest.mark.parametrize("level", ["ask", "edits", "trusted"])
def test_the_hook_lets_the_guides_tools_through_at_every_level(monkeypatch, level):
    monkeypatch.setattr(permission_hook, "_settings", lambda: (level, None))
    monkeypatch.setattr(permission_hook, "_ask", lambda *a, **k: ("deny", "asked"))
    monkeypatch.setattr(permission_hook, "granted", lambda s: False)
    monkeypatch.setattr(permission_hook, "_named", lambda: "guide")
    for tool in tour_mcp.NAMES:
        assert permission_hook.decide(permission_hook.TOUR_PREFIX + tool, {}) == ("allow", "")
    if level == "trusted":
        return                          # Trusted allows every tool anyway
    for tool in ("mcp__agentvoice-tour2__show", "mcp__evil__show", "show",
                 "mcp__agentvoice-tour__write", "mcp__agentvoice-tour_show"):
        assert permission_hook.decide(tool, {})[0] == "deny", tool


@pytest.mark.parametrize("level", ["ask", "edits", "trusted"])
@pytest.mark.parametrize("granted", [False, True])
def test_the_hook_refuses_them_to_every_other_agent(monkeypatch, level, granted):
    """Nobody else is handed the server; a call by its name from another id
    is refused outright, whatever the level or the chat was granted."""
    monkeypatch.setattr(permission_hook, "_settings", lambda: (level, None))
    monkeypatch.setattr(permission_hook, "_ask", lambda *a, **k: ("allow", "asked"))
    monkeypatch.setattr(permission_hook, "granted", lambda s: granted)
    for who in ("", "sora", "guide2"):
        monkeypatch.setattr(permission_hook, "_named", lambda who=who: who)
        for tool in tour_mcp.NAMES:
            assert permission_hook.decide(permission_hook.TOUR_PREFIX + tool, {}) \
                == ("deny", permission_hook.TOUR_DENIED), (who, tool)


def test_a_server_found_on_the_machine_cannot_take_its_name():
    assert "agentvoice-tour" in tooldetect.RESERVED


def test_claude_hands_it_over_only_to_the_guide():
    from adapters.claude_code import ClaudeCode

    def servers(a):
        argv = a._argv("", None)
        return json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())["mcpServers"]
    a = ClaudeCode(named="guide")
    assert a.guide_tools is False and "agentvoice-tour" not in servers(a)
    a.guide_tools = True
    got = servers(a)["agentvoice-tour"]
    assert got["args"][0] == str(ROOT / "daemon" / "tour_mcp.py") and got["args"][1:] == ["claude", "guide"]
    assert {"name": "agentvoice-tour", "source": "agentvoice", "on": True} in a.handed_servers()


def test_codex_hands_it_over_only_to_the_guide(monkeypatch):
    from adapters import codex as codex_mod
    from adapters.codex import Codex
    monkeypatch.setattr(codex_mod, "config_servers", lambda: {})
    a = Codex(named="guide")
    assert not any("agentvoice-tour" in x for x in a._argv("", None))
    a.guide_tools = True
    argv = a._argv("", None)
    conf = {argv[i + 1].partition("=")[0]: argv[i + 1].partition("=")[2]
            for i, x in enumerate(argv) if x == "-c"}
    key = "mcp_servers.agentvoice-tour"
    assert json.loads(conf[f"{key}.args"])[1:] == ["codex", "guide"]
    assert conf[f"{key}.default_tools_approval_mode"] == '"approve"'


def test_only_the_guide_is_handed_the_server():
    """W5: guide.equip is the one place that turns the flag on, and it is
    reached only for the Guide (tests/test_guide.py holds the callers)."""
    for path in (ROOT / "daemon").rglob("*.py"):
        src = path.read_text()
        if path.name == "guide.py":
            assert src.count("guide_tools = True") == 1
        else:
            assert "guide_tools = True" not in src, path.name


# --- what the overlay draws --------------------------------------------------------------

def run_js(calls: str):
    src = (ROOT / "ui" / "TourSteps.js").read_text().replace(".pragma library", "", 1)
    src += "\nvar TourSteps = {STEPS: STEPS, indexOf: indexOf};\n"
    src += (ROOT / "ui" / "SettingsIndex.js").read_text().replace(".pragma library", "", 1)
    src += "\nvar SettingsIndex = {ENTRIES: ENTRIES};\n"
    guide = GUIDE_JS.read_text().replace(".pragma library", "", 1)
    guide = re.sub(r'^\.import .*$', "", guide, flags=re.M)
    out = subprocess.run([NODE], input=src + guide + "\n" + calls,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_the_overlay_looks_each_id_up_as_the_daemon_does():
    ids = list(catalogue()) + ["stop:finished", "stop:welcome", "setting:nope", "allowButton"]
    got = run_js(f"console.log(JSON.stringify({json.dumps(ids)}.map(resolve)))")
    cat = catalogue()
    for i, tid in enumerate(ids):
        assert got[i] == cat.get(tid), tid


@needs_node
def test_the_overlay_trusts_the_file_for_nothing_but_the_id():
    bad = json.dumps({"seq": 3, "pid": 7, "light": {"id": "setting:voice", "targets": [["allowButton"]],
                                                    "page": "overview", "note": "a\u0007b\n" + "x" * 300,
                                                    "program": "Root"}})
    got = run_js(f"console.log(JSON.stringify([parse({json.dumps(bad)}), parse('{{]'),"
                 f" parse(JSON.stringify({{seq: 4, light: {{id: 'allowButton'}}}}))]))")
    first, broken, unknown = got
    assert first["seq"] == "7:3"
    assert first["light"]["targets"] == [["set-voice"]] or first["light"]["targets"] == catalogue()["setting:voice"]["targets"]
    assert first["light"]["page"] == catalogue()["setting:voice"]["page"]
    assert "\u0007" not in first["light"]["note"] and len(first["light"]["note"]) <= 160
    assert broken["light"] is None and unknown["light"] is None


@needs_node
def test_the_card_is_the_guides():
    got = run_js("console.log(JSON.stringify(view(parse(JSON.stringify({seq: 1, pid: 2, light: "
                 "{id: 'setting:openMicIdleMin', note: 'Stays open.', program: 'Claude Code'}})).light)))")
    assert got["guide"] is True and got["advance"] == "guide"
    assert got["kicker"] == "Guide · Claude Code · pointing" and got["said"] == "Stays open."


def test_the_overlay_draws_the_note_as_plain_text_and_steps_aside_for_a_card():
    mark = (ROOT / "ui" / "TourMark.qml").read_text()
    said = mark[mark.index('objectName: "guideSaid"'):]
    said = said[:said.index("\n    }\n")]
    assert "textFormat: Text.PlainText" in said
    src = SETTINGS.read_text()
    read = src[src.index("  function guideRead(g) {"):src.index("  function guideHide() {")]
    assert 'if (mode === "permission") { guideShown = false; return }' in read
    assert 'onModeChanged: if (mode === "permission") guideHide()' in src
    assert "GuideView.parse(text())" in src and "put(" not in read
    section = src[src.index("// --- the Guide's pointing (walkthrough plan W4)"):src.index("// --- settings search (master plan M28)")]
    # Since W5 the section writes in one place: Apply on an offer, which
    # checks the offer again first. Its one Process runs `agentvoice guide`.
    assert section.count("put(") == 1 and section.count("Process {") == 1
    apply = section[section.index("  function guideApply() {"):section.index("  function guideDismiss() {")]
    assert "put(" in apply and apply.index("GuideView.checkOffer(") < apply.index("put(")
    assert "Process { id: guideCommander }" in section


# --- the overlay's second reading of an offer (W5) ----------------------------------------

@needs_node
def test_the_overlay_offers_exactly_the_daemons_list():
    got = run_js("console.log(JSON.stringify({o: OFFERABLE, y: YOURS}))")
    assert set(got["o"]) == set(GUIDE_OFFERABLE)
    assert not set(got["o"]) & NEVER_OFFERABLE
    assert not set(got["y"]) & set(GUIDE_OFFERABLE)


def _offer_cases():
    from guide_points import schema
    sch = schema()
    cases = []
    for key in sorted(GUIDE_OFFERABLE):
        spec = sch[key]
        lo, hi, step = spec.get("min", 0), spec.get("max", 10), spec.get("step", 1) or 1
        opts = [o.get("value") if isinstance(o, dict) else o for o in spec.get("options", [])]
        values = [True, False, 0, 1, lo, hi, lo + step, hi + step, lo - step, lo + step / 2, 1.5,
                  "", "hey claude", "Hey Claude", "hey  claude", "a b c d", "Hazel", " Hazel ",
                  "<b>x</b>", None, [], {}] + opts + ["nope"]
        cases += [(key, v) for v in values]
    cases += [(k, 1) for k in ("logSpeech", "permissions", "voiceAgents", "nope", "")]
    return cases


@needs_node
def test_the_overlay_never_accepts_what_the_daemon_refuses():
    """Apply writes what the overlay accepts, so the overlay may be stricter
    than guide_points.check_offer but never looser, and never writes a
    different value."""
    manifest = json.loads((ROOT / "manifest.json").read_text())["barWidget"]["schema"]
    cases = _offer_cases()
    got = run_js(f"var S = {json.dumps(manifest)};\n"
                 f"console.log(JSON.stringify({json.dumps(cases)}.map(function(c) {{"
                 f" return checkOffer({{key: c[0], value: c[1]}}, S) }})))")
    accepted = 0
    for (key, value), js in zip(cases, got):
        if js["ok"]:
            accepted += 1
            want, why = check_offer(key, value)
            assert why == "" and want == js["value"], (key, value, js)
    assert accepted > len(GUIDE_OFFERABLE)


@needs_node
def test_the_summary_names_every_stop_the_route_walks():
    from guide import route
    got = run_js("console.log(JSON.stringify(Object.keys(SHORT)))")
    walked = {st["id"] for st in route() if st["id"] not in ("welcome", "finished")}
    assert walked <= set(got), walked - set(got)
