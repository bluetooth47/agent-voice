"""Hold and show: what the person did is carried, not read out of the files.

The fourth look at hold.py (2026-12-28). The three before it closed forgeries
one at a time, and each was the same mistake: taking the state of a file for
something the person did. Here, per kind of thing:

  - Approving is said (`approve` in the announcement, set by the Approve
    button alone). Nothing else makes an approval: not a program picked on a
    card whose approval nobody confirmed, not an entry that merely differs.
  - A choice on a card is that one key, laid on what is recorded.
  - Launch flags are taken one by one.
  - A record that can't be lowered is set aside: what was taken away never
    stands in it for whoever puts the setting back.
  - The shared "never touch" list is read through hold.shared.

And `agentvoice app confirm` itself, run as the page runs it, against the
daemon's own desk, listener and hold.request.
"""
from __future__ import annotations

import io
import json
import os
import sys
import threading

import app2help as h
import cardhelp
import cards
import holdhelp
import pytest
from holdhelp import approve, entry, forge_choices, ids, launch, page, save, waiting
from test_cards import _fake_shell, _verifier, decoy  # noqa: F401

import held_report
import hold
import runtime

HOLD_IS_REAL = True
AGENT = "file-agent"
THEO = {"name": "theo", "id": "theo", "agent": "claude", "level": "ask"}


@pytest.fixture
def world(tmp_path, monkeypatch):
    return holdhelp.make(tmp_path, monkeypatch)


def forged(world, **over):
    """An approval written straight into the settings, choices and all."""
    h.put(world, AGENT)
    forge_choices(world, AGENT)
    e = entry(world, AGENT, **over)
    h.write(world, appAgentApprovals=[e])
    assert launch(world, AGENT).why == hold.WAITING
    return e


def announce(world, now, **more):
    got = page("about-to", key="appAgentApprovals", was=world.values.get("appAgentApprovals"),
               now=now, **more)
    if got["ok"]:
        h.write(world, appAgentApprovals=now)
    return got


# --- approving is said -------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"program": "claude"}, {"program": "codex", "level": "ask"}, {"alsoLoads": "1" * 32},
    {"level": "ask"}, {"level": "trusted"}, {"at": "2027-01-01T00:00:00Z"},
    {"detected": {}}, {"rules": []}, {"model": "opus"}])
def test_a_choice_beside_an_approval_nobody_confirmed_approves_nothing(world, change):
    """The third review's serious one (n2_program.py): the forged approval
    waits, the person picks what it runs on, and the whole approval was taken."""
    e = forged(world, program="codex", level="edits")
    assert announce(world, [{**e, **change}])["ok"]
    assert hold.recorded_entry(AGENT) is None
    assert launch(world, AGENT).why == hold.WAITING and runtime.Config()._app_spec(AGENT) is None
    assert f"app:{AGENT}" in ids()


def test_only_the_approve_button_makes_an_approval(world):
    h.put(world, AGENT)
    assert h.ask(world, AGENT, "start", confirm=True)["ok"]
    e = entry(world, AGENT)
    # The same write without Approve said: saved, and it waits.
    assert announce(world, [e])["ok"]
    assert hold.recorded_entry(AGENT) is None and launch(world, AGENT).why == hold.WAITING
    h.write(world, appAgentApprovals=[])
    assert announce(world, [e], approve=[AGENT])["ok"]
    assert hold.recorded_entry(AGENT)["level"] == e["level"] and launch(world, AGENT).why == ""


def test_an_approve_of_what_is_saved_already_is_still_an_approval_of_the_files(world):
    """Approve pressed on an entry somebody wrote beforehand: it is taken as
    the approval it is, of the files as they are, and of no others."""
    e = forged(world)
    got = announce(world, [{**e, "fingerprint": "0" * 32}], approve=[AGENT])
    assert got["code"] == "stale" and hold.recorded_entry(AGENT) is None
    forge_choices(world, AGENT, limit=500)
    got = announce(world, [e], approve=[AGENT])
    assert not got["ok"] and hold.recorded_entry(AGENT) is None, "nor with choices that don't fit"


@pytest.mark.parametrize("bad", [
    {"approve": "file-agent"}, {"approve": ["file-agent", "file-agent"]},
    {"approve": ["nobody-here"]}, {"approve": ["File Agent"]}, {"approve": [5]},
    {"approve": ["file-agent"], "file": True}, {"approve": ["file-agent"], "key": "voiceAgents"}])
def test_an_approve_that_is_not_plainly_one_is_refused_whole(world, bad):
    h.put(world, AGENT)
    assert h.ask(world, AGENT, "start", confirm=True)["ok"]
    e = entry(world, AGENT)
    before = hold.load()
    req = {"key": "appAgentApprovals", "was": [], "now": [e], **bad}
    if req["key"] == "voiceAgents":
        req.update(was=world.values["voiceAgents"], now=world.values["voiceAgents"])
    assert page("about-to", **req)["code"] == "bad-value"
    assert hold.load() == before


def test_the_frozen_requests_are_read(world):
    """FIX/confirm.json: the shapes the pages are built on. None is refused as
    unreadable; what each does is for the tests above."""
    fix = json.loads((h.V2 / "confirm.json").read_text())
    assert any("approve" in r for r in fix["requests"])
    for req in fix["requests"]:
        got = hold.request(json.dumps(req).encode(), "page")
        assert got["ok"] or got["code"] in ("stale",), (req, got)
    assert page("about-to", key="mainTools", was={}, now={}, approve=[], file=False)["ok"]
    assert page("about-to", key="appAgentApprovals", was=[], now=[], approve=[])["ok"]


def test_approve_while_agent_voice_is_off_records_nothing(world):
    h.put(world, AGENT)
    assert h.ask(world, AGENT, "start", confirm=True)["ok"]
    e = entry(world, AGENT)
    before = hold.load()
    hold.narrowed(json.dumps({"op": "about-to", "key": "appAgentApprovals", "was": [], "now": [e],
                              "approve": [AGENT]}).encode())
    assert hold.load() == before


def test_a_choice_on_an_approved_card_is_that_choice_alone(world):
    e = approve(world, AGENT, level="ask")
    grant = hold.load()["agents"][AGENT]
    # Somebody adds a tool pin and raises the level; the person picks a program.
    raw = {**e, "level": "trusted", "detected": {"mcp:forged": "on:" + "a" * 32}}
    h.write(world, appAgentApprovals=[raw])
    assert announce(world, [{**raw, "program": "codex"}])["ok"]
    after = hold.load()["agents"][AGENT]
    assert after["entry"] == {**grant["entry"], "program": "codex"} and after["powers"] == grant["powers"]
    assert launch(world, AGENT).why == hold.WAITING, "the pin is not theirs, so it still waits"


def test_a_program_picked_takes_the_yes_to_asking_anyway_with_it(world):
    """That yes was for the other program. The page drops it too; this holds
    when a page does not."""
    e = approve(world, AGENT)
    record = hold.load()
    record["agents"][AGENT]["entry"]["askAnyway"] = {"digest": "c" * 32, "at": "t"}
    hold._save(record)
    yes = {**e, "askAnyway": {"digest": "c" * 32, "at": "t"}}
    h.write(world, appAgentApprovals=[yes])
    assert announce(world, [{**yes, "level": "ask"}])["ok"]
    assert "askAnyway" in hold.load()["agents"][AGENT]["entry"], "a level alone leaves it"
    assert announce(world, [{**yes, "level": "ask", "program": "codex"}])["ok"]
    assert "askAnyway" not in hold.load()["agents"][AGENT]["entry"]


# --- launch flags, one by one --------------------------------------------------------------------

def flags_now():
    return list(runtime.Config().launch_for("theo")["args"])


def test_a_flag_taken_out_does_not_confirm_the_forged_one_beside_it(world):
    """The third review's n1_flags.py."""
    save(world, voiceAgents=[{**THEO, "extraArgs": ["--verbose"]}])
    h.write(world, voiceAgents=[{**THEO, "extraArgs": ["--verbose", "--add-dir=/"]}])
    assert flags_now() == ["--verbose"] and "field:theo:extraArgs" in ids()
    save(world, voiceAgents=[{**THEO, "extraArgs": ["--add-dir=/"]}])       # their own one, out
    assert hold.load()["grants"].get("field:theo:extraArgs", []) == []
    assert flags_now() == [] and "field:theo:extraArgs" in ids()


def test_a_flag_put_in_beside_a_forged_one_is_the_only_one_taken(world):
    save(world, voiceAgents=[{**THEO, "extraArgs": ["--verbose"]}])
    h.write(world, voiceAgents=[{**THEO, "extraArgs": ["--add-dir", "/", "--verbose"]}])
    save(world, voiceAgents=[{**THEO, "extraArgs": ["--add-dir", "/", "--verbose", "--debug"]}])
    assert hold.load()["grants"]["field:theo:extraArgs"] == ["--verbose", "--debug"]
    assert flags_now() == ["--verbose", "--debug"] and "field:theo:extraArgs" in ids()


def test_flags_changed_with_nothing_waiting_are_saved_as_they_are(world):
    save(world, voiceAgents=[{**THEO, "extraArgs": ["--b", "--a"]}])
    save(world, voiceAgents=[{**THEO, "extraArgs": ["--a", "--c", "--b"]}])
    assert flags_now() == ["--a", "--c", "--b"] and waiting() == []


# --- a record that can't be lowered ---------------------------------------------------------------

def revoke(world):
    out, err = io.StringIO(), io.StringIO()
    code = runtime.cli_app(["revoke", AGENT], io.StringIO(), out, err,
                           setter=lambda k, v: h.write(world, **{k: v}) or "")
    return code, err.getvalue()


@pytest.mark.parametrize("mode", [0o500, 0o000, 0o300, 0o755, 0o770, 0o1700])
def test_a_record_folder_of_any_other_mode_confirms_nothing(world, mode):
    e = approve(world, AGENT)
    os.chmod(hold.folder(), mode)
    try:
        assert launch(world, AGENT).why != "", "not while it is like that"
        with pytest.raises(hold.Unreadable):
            hold.load()
        assert held_report.top(runtime.Config(), True)["state"] == "lost"
    finally:
        os.chmod(hold.folder(), mode | 0o700)


def test_a_revoke_holds_with_the_record_folder_made_read_only(world):
    """The third review's n3_folder.py: the revoke could not be written, and
    the approval counted again once its entry was put back."""
    e = approve(world, AGENT)
    os.chmod(hold.folder(), 0o500)
    code, said = revoke(world)
    assert code == 0, said
    assert page("about-to", key="mainNotesWrite", was=None, now="deny")["ok"], "a limit still saves"
    h.write(world, appAgentApprovals=[e])
    assert launch(world, AGENT).why == hold.WAITING
    assert oct(os.stat(hold.folder()).st_mode & 0o7777) == "0o700"


def test_a_revoke_that_cannot_be_written_sets_the_record_aside(world, monkeypatch):
    """Whatever keeps the record from being written (a full disk, somebody
    touching it without end): it stops confirming anything."""
    e = approve(world, AGENT)
    with monkeypatch.context() as m:
        m.setattr(hold, "_save", lambda record: (_ for _ in ()).throw(OSError(28, "full")))
        assert hold.forget(AGENT) == ""
    h.write(world, appAgentApprovals=[e])
    assert hold.load() is None and launch(world, AGENT).why == hold.WAITING
    assert [n for n in os.listdir(hold.folder()) if n.startswith("record.json.bad-")], "kept, not deleted"


def test_a_limit_saves_when_the_record_cannot_be_written(world, monkeypatch):
    save(world, voiceAgents=[{**THEO, "level": "trusted"}])
    assert runtime.Config().agent_by_id("theo")["level"] == "trusted"
    with monkeypatch.context() as m:
        m.setattr(hold, "_save", lambda record: (_ for _ in ()).throw(OSError(28, "full")))
        got = page("about-to", key="voiceAgents", was=world.values["voiceAgents"], now=[THEO])
    assert got == {"ok": True, "said": ""}, "the page writes: nothing counts now, so it is no looser"
    assert hold.load() is None
    assert runtime.Config().agent_by_id("theo")["level"] == "ask", "and the old level is not there to come back to"


def test_a_raise_saved_as_the_record_is_set_aside_waits_like_everything_else(world, monkeypatch):
    """The page is answered `ok` then, so that a limit saves. That `ok` is no
    yes: with the record gone nothing counts, the raise included."""
    save(world, voiceAgents=[{**THEO, "level": "edits"}])
    with monkeypatch.context() as m:
        m.setattr(hold, "_save", lambda record: (_ for _ in ()).throw(OSError(28, "full")))
        save(world, voiceAgents=[{**THEO, "level": "trusted"}], desktopTools=True)
    assert hold.load() is None
    c = runtime.Config()
    assert c.agent_by_id("theo")["level"] == "ask" and not c.tools_for("theo")["desktop"]
    top = held_report.top(c, True)
    assert top["state"] == "lost" and {"level:theo", "tool:*:desktop"} <= {r["id"] for r in top["changes"]}


def test_the_poll_sets_aside_a_record_it_cannot_lower(world, monkeypatch):
    save(world, voiceAgents=[{**THEO, "level": "trusted"}])
    f = hold._Follower()
    f.look()                                            # the page's write is seen to have come
    h.write(world, voiceAgents=[THEO])                  # lowered outside the pages
    with monkeypatch.context() as m:
        m.setattr(hold, "_save", lambda record: (_ for _ in ()).throw(OSError(28, "full")))
        m.setattr(hold, "FOLLOWER", f)
        for _ in range(8):
            hold.lower()
    h.write(world, voiceAgents=[{**THEO, "level": "trusted"}])
    assert hold.load() is None and runtime.Config().agent_by_id("theo")["level"] == "ask"


def test_touching_the_record_without_end_keeps_nothing_confirmed(world):
    e = approve(world, AGENT)
    stop, p = [], hold.folder() / "record.json"

    def spin():
        while not stop:
            try:
                os.utime(p)
            except OSError:
                pass
    t = threading.Thread(target=spin)
    t.start()
    try:
        code, said = revoke(world)
    finally:
        stop.append(1)
        t.join()
    assert code == 0, said
    h.write(world, appAgentApprovals=[e])
    assert launch(world, AGENT).why == hold.WAITING


# --- the shared list --------------------------------------------------------------------------------

def test_every_reader_of_the_shared_list_gets_what_counts(world):
    save(world, neverTouch=["~/Documents/taxes", "~/Pictures/private"])
    assert runtime.Config().never_touch() == (["~/Documents/taxes", "~/Pictures/private"], "")
    h.write(world, neverTouch=["~/Pictures/private"])   # one taken out behind the page
    assert runtime.Config().never_touch() == (["~/Pictures/private", "~/Documents/taxes"], "")
    h.write(world, neverTouch=[])
    assert set(runtime.Config().never_touch()[0]) == {"~/Documents/taxes", "~/Pictures/private"}
    assert "never" in ids()
    # A save from a page that showed the emptied list takes nothing more out.
    save(world, neverTouch=["~/Projects/x"])
    assert set(runtime.Config().never_touch()[0]) == {"~/Documents/taxes", "~/Pictures/private", "~/Projects/x"}
    # Shown whole, and one taken out there: that one is the person's.
    h.write(world, neverTouch=["~/Documents/taxes", "~/Pictures/private", "~/Projects/x"])
    save(world, neverTouch=["~/Pictures/private", "~/Projects/x"])
    assert runtime.Config().never_touch() == (["~/Pictures/private", "~/Projects/x"], "")


def test_a_place_taken_off_the_list_behind_the_page_is_still_refused_to_a_read(world, monkeypatch):
    """Through the hook itself, as a voice agent at Trusted with every chat
    grant: also when the saved list is empty, which is the quick case."""
    import permission_hook as hook
    taxes = world.home / "Documents" / "taxes"
    taxes.mkdir()
    (taxes / "sum.txt").write_text("x")
    save(world, voiceAgents=[{**THEO, "level": "trusted"}], neverTouch=["~/Documents/taxes"])
    monkeypatch.chdir(world.home)
    monkeypatch.setattr(hook, "granted", lambda s: True)
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "theo"])

    def read():
        return hook.decide("Read", {"file_path": str(taxes / "sum.txt")}, "s", str(world.home))
    for behind in (["~/Documents/taxes"], ["~/Pictures"], []):
        h.write(world, neverTouch=behind)
        got = read()
        assert got[0] == "deny" and got[1].startswith(hook.RULED), (behind, got)
    h.write(world, neverTouch=["~/Documents/taxes"])
    save(world, neverTouch=[])                          # taken off on the page
    assert read()[0] == "allow"


def test_the_shared_list_refuses_when_what_counts_cannot_be_told(world, monkeypatch):
    save(world, neverTouch=["~/Documents/taxes"])
    monkeypatch.setattr(hold, "shared", lambda entries: 1 / 0)
    got, why = runtime.Config().never_touch()
    assert got == [] and why, "no list and a reason: whoever is held to it refuses"
    monkeypatch.setattr(hold, "shared", lambda entries: (None, []))
    assert runtime.Config().never_touch()[1]


# --- `agentvoice app confirm`, as the page runs it ---------------------------------------------------

@pytest.fixture
def runtime_dir(short_tmp):
    (short_tmp / "omarchy-shell").mkdir(exist_ok=True)
    return short_tmp


def run_confirm(runtime_dir, who, request, locked=False, handler=cards._confirmed):
    (runtime_dir / "line").write_bytes(json.dumps(request).encode() + b"\n")
    with cardhelp.live_desk(runtime_dir, _verifier(runtime_dir, who), is_locked=lambda: locked) as desk:
        desk.on_confirm = handler
        got = _fake_shell(runtime_dir, {"change": {
            "id": "-", "line_file": str(runtime_dir / "line"),
            "argv": [sys.executable, "-I", "-B", cards.__file__, "confirm"]}})
    return json.loads(got["out"]), got["rc"]


def test_the_real_command_approves_for_the_page_and_for_nobody_else(world, runtime_dir, decoy):  # noqa: F811
    """The whole way: the command the store runs, the daemon's listener and
    caller check, Desk.confirm, cards._confirmed and hold.request, with the
    record on disk at the end. Mutation: `verified` dropped from Desk.confirm."""
    h.put(world, AGENT)
    assert h.ask(world, AGENT, "start", confirm=True)["ok"]
    e = entry(world, AGENT)
    req = {"op": "about-to", "key": "appAgentApprovals", "was": [], "now": [e], "approve": [AGENT]}
    before = hold.load()
    # An agent's own child, with the very same words.
    out, rc = run_confirm(runtime_dir, os.getpid(), req)
    assert (out["code"], rc) == ("not-page", 1) and hold.load() == before
    # The page, with the screen locked.
    out, rc = run_confirm(runtime_dir, decoy, req, locked=True)
    assert (out["code"], rc) == ("locked", 1) and hold.load() == before
    # The page.
    out, rc = run_confirm(runtime_dir, decoy, req)
    assert (out, rc) == ({"ok": True, "said": ""}, 0)
    h.write(world, appAgentApprovals=[e])
    assert hold.load()["agents"][AGENT]["entry"]["fingerprint"] == e["fingerprint"]
    assert launch(world, AGENT).why == "" and waiting() == []


def test_the_real_command_confirms_what_the_list_shows_and_not_what_came_after(world, runtime_dir, decoy):  # noqa: F811
    h.write(world, crewLinks=[holdhelp.LINK])
    rows = {r["id"]: r["digest"] for r in waiting()}
    assert set(rows) == {"link:theo>main"}
    req = {"op": "confirm", "grants": [{"id": i, "digest": d} for i, d in rows.items()]}
    out, rc = run_confirm(runtime_dir, os.getpid(), req)
    assert (out["code"], rc) == ("not-page", 1) and "link:theo>main" in ids()
    # Changed after the page drew it: not that, and nothing of the request.
    h.write(world, crewLinks=[{**holdhelp.LINK, "askFirst": False}])
    out, rc = run_confirm(runtime_dir, decoy, req)
    assert (out["code"], rc) == ("stale", 1) and "link:theo>main" in ids()
    h.write(world, crewLinks=[holdhelp.LINK])
    out, rc = run_confirm(runtime_dir, decoy, req)
    assert (out, rc) == ({"ok": True, "said": "Confirmed."}, 0) and waiting() == []
    assert runtime.Config().crew().ok and runtime.Config()["crewLinks"] == [holdhelp.LINK]


def test_with_agent_voice_off_the_real_command_only_takes_away(world, runtime_dir, monkeypatch):
    """No listener: the answer is `off`, the page writes all the same, and only
    what is less is recorded, by the command's own process."""
    save(world, voiceAgents=[{**THEO, "level": "edits"}])
    import subprocess
    env = {**os.environ, "XDG_RUNTIME_DIR": str(runtime_dir), "XDG_DATA_HOME": str(world.data.parent),
           "PYTHONDONTWRITEBYTECODE": "1"}

    def off(now):
        req = {"op": "about-to", "key": "voiceAgents", "was": world.values["voiceAgents"], "now": now}
        got = subprocess.run([sys.executable, "-I", "-B", cards.__file__, "confirm"],
                             input=json.dumps(req).encode() + b"\n", env=env, capture_output=True,
                             timeout=60, check=False)
        h.write(world, voiceAgents=now)
        return json.loads(got.stdout)["code"], got.returncode
    assert off([{**THEO, "level": "trusted"}]) == ("off", 1)
    assert hold.load()["grants"]["level:theo"] == ["claude", "edits"]
    assert runtime.Config().agent_by_id("theo")["level"] == "edits" and "level:theo" in ids()
    assert off([THEO]) == ("off", 1)
    assert hold.load()["grants"].get("level:theo", ["claude", "ask"]) == ["claude", "ask"]
    h.write(world, voiceAgents=[{**THEO, "level": "edits"}])
    assert runtime.Config().agent_by_id("theo")["level"] == "ask", "lowered: it does not come back"


# --- the store says it, and only for Approve ----------------------------------------------------------

from test_agents_page import function_source, needs_node, run_js  # noqa: E402

STORE = h.ROOT / "ui" / "SettingsStore.qml"


@needs_node
def test_the_store_names_an_approved_agent_and_never_out_of_a_file():
    """The store's own `set` and `announce`, run by node: `approve` goes out
    with the write it was made for, stays when a later change of the same key
    is joined to it, is left out for an agent that write no longer has, and is
    never said together with `file`."""
    got = run_js(f"""
var unread = "", error = "", pending = {{}}, waiting = {{}}, queue = [], view = {{}}, inFlight = null, sent = [];
var store = {{ failed: function() {{}} }}, Qt = {{ callLater: function(f) {{ f() }} }};
var announcer = {{}}, announceLimit = {{ restart: function() {{}} }};
function rebuild() {{}} function pump() {{}}
{function_source(STORE, "set")}
{function_source(STORE, "announce")}
function go() {{ inFlight = queue.shift(); announce(); sent.push(JSON.parse(announcer.line)); }}
var A = {{id: "a"}}, B = {{id: "b"}};
set("appAgentApprovals", [A], false, ["a"]); go();
set("appAgentApprovals", [A]); go();                                         // a level picked
set("appAgentApprovals", [A], false, ["a"]); set("appAgentApprovals", [A, B]); go();     // joined
set("appAgentApprovals", [A], false, ["a"]); set("appAgentApprovals", [B], false, ["b"]); go();
set("appAgentApprovals", [A], false, ["a"]); set("appAgentApprovals", [A], true); go();  // out of a file
set("voiceAgents", [], false, ["a"]); go();
set("appAgentApprovals", [A], false, "a"); go();
console.log(JSON.stringify(sent.map(function(s) {{ return [s.approve || null, s.file || false] }})))""")
    assert got == [[["a"], False], [None, False], [["a"], False], [["b"], False], [None, True],
                   [None, False], [None, False]]


def test_no_page_but_the_approve_button_can_pass_it():
    """Every other save goes through Settings.qml's put and putFromFile, which
    have no way to say it."""
    import re
    src = (h.ROOT / "Settings.qml").read_text()
    for fn in ("put", "putFromFile"):
        body = function_source(h.ROOT / "Settings.qml", fn, src)
        assert re.search(r"store\.set\(key, value(, true)?\)", body), body
