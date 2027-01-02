"""Crew links and quarantine (master plan M8): the rules, the settings that
hold them, and the Crew map page's copy of them.

What has to hold:

- no link, an empty or missing list, is nothing allowed; a link allows only
  what it lists, in its own direction;
- a list that cannot be read -- not a list, an entry that is not exactly a
  link, an unknown ability, a pair twice, a self-link, too long, `null`,
  settings that cannot be read at all -- allows nothing, and says why;
- a quarantined agent starts nothing, and a link into one carries only ask
  and delegate;
- "Link everyone as before" is every ordered pair, everything allowed;
- the page reads the lists exactly as the daemon does, and each of its
  edits writes exactly the list it says (run in node, as test_agents_page
  runs the Agents page).

The daemon's use of all this -- the four checks, the sweep, quarantine
carried out -- is driven end to end in test_collab.py, section M8.

Application agents (G1 items 16 to 21, node EC): `Crew` is handed the
approved ids (`apps`) and the waiting ones (`held`). A link into an approved
one carries only ask and delegate; a pass or a message to one is refused
with its own sentence, link or no link; a link out of one, and any link into
or out of a waiting one, counts for nothing; unreadable settings and a
quarantined caller refuse first, as before; "Link everyone" leaves them out;
the validator knows their ids and refuses what would say more than happens;
the link limit is a flat 704, whatever agents there are; and with none
given every rule is today's, which keeps the page's copy in step (E5 adds
the page's parity cases). Teams grant nothing and are never read here.

And for the drawn map (M9): nothing the page saves skips the daemon's own
validator (`agentvoice crew check`, crew_links.check_write), which refuses
duplicates, self-links, ids nobody has (removed or renamed) unless that link
was already saved, abilities that cannot go into quarantine, links out of
it, and an oversize list; the page trims what quarantine lets a link carry
before asking, so the map and the table never trip it by themselves; and
the layout file the map keeps is never read by the daemon.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import crew_links
from crew_links import ABILITIES, Crew, everyone, parse_links, parse_quarantine

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "pages" / "CrewMapPage.qml"


def link(frm, to, allow=("ask",), **kw):
    return {"from": frm, "to": to, "allow": list(allow), **kw}


# --- reading the list --------------------------------------------------------------

def test_a_good_list_is_normalised():
    links, why = parse_links([link("main", "sora", ["pass", "ask"]),
                              link("sora", "main", [], askFirst=True)])
    assert why == ""
    assert links == [{"from": "main", "to": "sora", "allow": ["ask", "pass"], "askFirst": False},
                     {"from": "sora", "to": "main", "allow": [], "askFirst": True}]


UNREADABLE = [
    None, "everyone", {"from": "main"}, 3,
    ["not a link"],
    [link("main", "sora") | {"note": "hi"}],              # a key no link has
    [{"to": "sora", "allow": ["ask"]}],                    # no from
    [link("Main", "sora")],                                # not an id
    [link("main", "main")],                                # itself
    [{"from": "main", "to": "sora"}],                      # no allow
    [{"from": "main", "to": "sora", "allow": "ask"}],      # allow not a list
    [link("main", "sora", ["ask", "shout"])],              # unknown ability
    [link("main", "sora", ["ask", "ask"])],                # twice
    [link("main", "sora", ["ask"], askFirst="yes")],       # askFirst not a bool
    [link("main", "sora"), link("main", "sora", ["pass"])],   # the pair twice
    [link("a", f"b{i}") for i in range(crew_links.LINKS_MAX + 1)],
]


@pytest.mark.parametrize("raw", UNREADABLE, ids=range(len(UNREADABLE)))
def test_anything_but_a_list_of_links_is_unreadable_and_says_why(raw):
    links, why = parse_links(raw)
    assert links is None and why


def test_an_unknown_id_is_not_malformed_it_matches_nothing():
    links, why = parse_links([link("main", "gone")])
    assert why == "" and Crew(links, frozenset()).abilities("main", "sora") == []


@pytest.mark.parametrize("raw", [None, "sora", ["Sora"], [1], ["x"] * (crew_links.QUARANTINE_MAX + 1)])
def test_a_quarantine_list_that_is_not_ids_is_unreadable(raw):
    ids, why = parse_quarantine(raw)
    assert ids is None and why


def test_a_quarantine_id_twice_is_one_id():
    assert parse_quarantine(["sora", "sora"]) == (frozenset({"sora"}), "")


# --- what a link allows --------------------------------------------------------------

def test_direction_and_ability_both_matter():
    crew = Crew.from_raw([link("main", "sora", ["delegate"])], [])
    assert crew.allows("main", "sora", "delegate")
    assert not crew.allows("main", "sora", "ask")
    assert not crew.allows("sora", "main", "delegate")
    assert crew.reach("main") == {"sora": ["delegate"]} and crew.reach("sora") == {}
    assert crew.reached_by("sora") == {"main": ["delegate"]}


def test_nobody_linked_allows_nothing():
    for raw in ([], ):
        crew = Crew.from_raw(raw, [])
        assert crew.ok and not any(crew.allows(a, b, x) for a in ("main", "sora")
                                   for b in ("main", "sora") for x in ABILITIES)


def test_quarantine_out_is_nothing_and_in_is_ask_or_delegate():
    crew = Crew.from_raw(everyone(["main", "sora"]), ["sora"])
    assert crew.abilities("sora", "main") == []
    assert crew.abilities("main", "sora") == ["ask", "delegate"]
    assert not crew.starts_anything("sora") and crew.starts_anything("main")


def test_unreadable_allows_nothing_and_holds_everyone_apart():
    for crew in (Crew.from_raw("x", []), Crew.from_raw([], "x"),
                 Crew.from_raw(everyone(["main", "sora"]), [], readable=False)):
        assert not crew.ok and crew.why
        assert crew.abilities("main", "sora") == [] and crew.is_quarantined("main")
        why, code = crew_links.refusal(crew, "main", "sora", "ask", "Sora")
        assert code == "crew-unreadable" and "can't be read" in why


def test_ask_first_is_per_link():
    crew = Crew.from_raw([link("main", "sora", askFirst=True), link("sora", "main")], [])
    assert crew.asks_first("main", "sora") and not crew.asks_first("sora", "main")


def test_link_everyone_is_every_ordered_pair_with_everything():
    got = everyone(["main", "sora", "hazel", "sora", "Bad"])
    assert len(got) == 6
    assert {(e["from"], e["to"]) for e in got} == {
        (a, b) for a in ("main", "sora", "hazel") for b in ("main", "sora", "hazel") if a != b}
    assert all(e["allow"] == list(ABILITIES) and e["askFirst"] is False for e in got)
    assert parse_links(got) == (got, "")


@pytest.mark.parametrize("case,code", [
    (dict(links=[], q=[], frm="main"), "no-link"),
    (dict(links=[link("main", "sora", ["pass"])], q=[], frm="main"), "no-link"),
    (dict(links=[link("main", "sora")], q=["main"], frm="main"), "quarantined"),
    (dict(links=[link("main", "sora", ["message"])], q=["sora"], frm="main", ab="message"),
     "quarantined"),
    (dict(links=[link("main", "sora")], q=[], frm="main"), ""),
])
def test_each_refusal_has_its_code_and_a_sentence(case, code):
    crew = Crew.from_raw(case["links"], case["q"])
    why, got = crew_links.refusal(crew, case["frm"], "sora", case.get("ab", "ask"), "Sora")
    assert got == code and bool(why) == bool(code)
    if code == "no-link":
        assert "no link from you to Sora" in why


def test_the_audit_log_takes_every_code():
    import audit
    assert set(crew_links.CODES) <= audit.REASONS


# --- the settings ---------------------------------------------------------------------

def test_missing_keys_are_nobody_linked_and_nobody_held(cfg_factory):
    cfg = cfg_factory()
    crew = cfg.crew()
    assert crew.ok and crew.links == [] and crew.quarantined == frozenset()
    assert cfg.crew_links() == [] and cfg.quarantined() == frozenset()


def test_a_broken_link_list_leaves_the_quarantine_readable(cfg_factory):
    """Found live in M8: a malformed crewLinks made quarantined() None,
    which hid every agent's crew tools -- no call could then say it was
    refused -- and refused every agent's communal notes."""
    cfg = cfg_factory(crewLinks="broken by hand", crewQuarantine=["sora"],
                      voiceAgents=[{"id": "sora", "name": "sora", "agent": "claude"}])
    assert not cfg.crew().ok
    assert cfg.quarantined() == frozenset({"sora"})
    import crew_mcp
    assert crew_mcp.offers_collab(cfg, "") and not crew_mcp.offers_collab(cfg, "sora")


def test_an_agent_whose_only_links_go_to_application_agents_is_offered_the_tools(
        cfg_factory, monkeypatch):
    """E4b2a (G1 item 22 row 4): the main agent with no voice agent, linked
    to an approved application agent alone, is offered the collaboration
    tools -- by the rule the daemon uses to let its warm process go when it
    changes, as by its crew server's list (listed_tools, has_colleague) --
    and with no link it is not. An application agent never is. Mutation:
    drop `has_colleague` from `offers_collab` and the unlinked main agent
    is offered them, so the first link would never let its process go."""
    import crew_mcp
    link = {"from": "main", "to": "web-agent", "allow": ["ask"], "askFirst": False}
    cfg = cfg_factory(mainCollaboration="allow", crewLinks=[link])
    monkeypatch.setattr(cfg, "app_state",
                        lambda: (frozenset({"web-agent"}), frozenset(), ""))
    monkeypatch.setattr(cfg, "app_claimed", lambda agent_id: agent_id == "web-agent")
    assert cfg.agents() == []
    assert crew_mcp.offers_collab(cfg, "")
    cfg._values["crewLinks"] = []
    assert not crew_mcp.offers_collab(cfg, "")
    cfg._values["crewLinks"] = [link]
    monkeypatch.setattr(cfg, "app_state",
                        lambda: (frozenset(), frozenset({"web-agent"}), ""))
    assert not crew_mcp.offers_collab(cfg, ""), "a link to one waiting counts for nothing"
    assert not crew_mcp.offers_collab(cfg, "web-agent")
    assert not crew_mcp.offers_chats(cfg, "web-agent")


def test_null_in_place_of_a_list_is_unreadable(cfg_factory):
    assert cfg_factory(crewLinks=None).crew_links() is None
    assert cfg_factory(crewQuarantine=None).quarantined() is None


def test_a_broken_or_doubled_shell_json_is_unreadable(tmp_path, monkeypatch):
    import runtime
    shell = tmp_path / "shell.json"
    monkeypatch.setattr(runtime, "SHELL_JSON", shell)
    entry = ('{"id": "duaneoca.agentvoice", "crewLinks": [{"from": "main", "to": "sora", '
             '"allow": ["ask"]}]%s}')
    shell.write_text('{"bar": {"layout": {"right": [' + entry % "" + ']}}}')
    cfg = runtime.Config()
    assert cfg.crew().allows("main", "sora", "ask")
    shell.write_text('{"bar": {"layout": {"right": [' + entry % ', "crewLinks": []' + ']}}}')
    cfg = runtime.Config()
    assert not cfg.crew().ok, "a key given twice says two things"
    shell.write_text('{"bar": ')
    assert not runtime.Config().crew().ok
    assert runtime.Config().quarantined() is None


# --- the page's copy, run in node -------------------------------------------------------

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed, so the page's JavaScript cannot be run")

PAGE_FUNCTIONS = ["validId", "isAppLike", "applicationLine", "parseLinks", "parseQuarantine", "isQuarantined", "linkOf",
                  "effectiveOf", "allowOn", "countingLink", "reachOf", "reachedBy", "everyoneLinks", "copyLinks", "withLink",
                  "withAbility", "abilityTweaked", "withAskFirst", "askFirstTweaked", "withoutLink", "quarantineLoses",
                  "linksQuarantining", "trimmed", "withReverse", "parseLayout"]


def page_const(name: str):
    """A constant the page declares as `readonly property ... NAME: VALUE`,
    read out of its source, so the page's own number is what is tested."""
    m = re.search(r"readonly property \w+ " + name + r": (.+)", PAGE.read_text())
    assert m, name
    text = m.group(1).split(" //")[0].strip()
    if re.fullmatch(r"\d+( \* \d+)*", text):
        out = 1
        for n in text.split(" * "):
            out *= int(n)
        return out
    return json.loads(text)


def page_js(calls: str, links_raw, quarantine_raw, apps=(), held=()) -> object:
    from test_agents_page import function_source, run_js
    fns = "\n".join(function_source(PAGE, n) for n in PAGE_FUNCTIONS)
    script = f"""
var page = {{ abilities: ["ask", "delegate", "message", "pass"], intoQuarantine: ["ask", "delegate"],
              heldLinks: {{}}, heldApart: [], abilityWords: {{}},
              intoApp: {json.dumps(page_const("intoApp"))}, linksMax: {json.dumps(page_const("linksMax"))},
              appIds: {json.dumps(sorted(apps))}, heldIds: {json.dumps(sorted(held))} }};
{fns}
page.validId = validId; page.isAppLike = isAppLike; page.isQuarantined = isQuarantined; page.linkOf = linkOf;
page.effectiveOf = effectiveOf;
var rl = parseLinks({json.dumps(links_raw)}), rq = parseQuarantine({json.dumps(quarantine_raw)});
page.readable = rl.links !== null && rq.ids !== null;
page.links = rl.links || []; page.quarantine = rq.ids || [];
process.stdout.write(JSON.stringify((function() {{ {calls} }})()));
"""
    return run_js(script)


CASES = [
    ([], []),
    (everyone(["main", "sora", "hazel"]), []),
    (everyone(["main", "sora", "hazel"]), ["sora"]),
    ([link("main", "sora", ["delegate", "message"], askFirst=True), link("sora", "hazel", ["pass"])],
     ["hazel"]),
] + [(raw, []) for raw in UNREADABLE if raw is not None] + [([], "x"), ([], ["Bad"])]


@needs_node
@pytest.mark.parametrize("links_raw,q_raw", CASES, ids=range(len(CASES)))
def test_the_page_reads_the_lists_as_the_daemon_does(links_raw, q_raw):
    ids = ["main", "sora", "hazel"]
    got = page_js(f"""
      var out = {{ links: rl.links, linksWhy: rl.why !== "", q: rq.ids, qWhy: rq.why !== "", eff: {{}} }};
      var ids = {json.dumps(ids)};
      for (var i = 0; i < ids.length; i++) for (var j = 0; j < ids.length; j++)
        out.eff[ids[i] + ">" + ids[j]] = effectiveOf(ids[i], ids[j]);
      return out;""", links_raw, q_raw)
    links, why_l = parse_links(links_raw)
    q, why_q = parse_quarantine(q_raw)
    assert got["links"] == links and got["linksWhy"] == bool(why_l)
    assert (got["q"] is None) == (q is None) and set(got["q"] or []) == set(q or [])
    assert got["qWhy"] == bool(why_q)
    crew = Crew.from_raw(links_raw, q_raw)
    for a in ids:
        for b in ids:
            assert got["eff"][f"{a}>{b}"] == crew.abilities(a, b), (a, b)


@needs_node
def test_each_edit_writes_exactly_the_list_it_says():
    """What the clicks write: the whole list, every other link untouched,
    and each result a list the daemon reads."""
    start = [link("main", "sora", ["ask", "pass"]), link("sora", "main", ["message"], askFirst=True)]
    got = page_js("""return {
        add: withLink("main", "hazel"), addAgain: withLink("main", "sora"),
        addSelf: withLink("sora", "sora"),
        on: withAbility("main", "sora", "delegate", true),
        off: withAbility("main", "sora", "pass", false),
        first: withAskFirst("main", "sora", true),
        del: withoutLink("sora", "main"),
        everyone: everyoneLinks(["main", "sora"]),
        quarantine: linksQuarantining("sora"), loses: quarantineLoses("sora") };""",
                  start, [])
    norm = parse_links(start)[0]
    assert got["add"] == norm + [{"from": "main", "to": "hazel", "allow": ["ask"], "askFirst": False}]
    assert got["addAgain"] == norm and got["addSelf"] == norm
    assert got["on"][0]["allow"] == ["ask", "delegate", "pass"] and got["on"][1] == norm[1]
    assert got["off"][0]["allow"] == ["ask"] and got["off"][1] == norm[1]
    assert got["first"][0]["askFirst"] is True and got["first"][1] == norm[1]
    assert got["del"] == [norm[0]]
    assert got["everyone"] == everyone(["main", "sora"])
    # Quarantining Sora: its link out goes, its link in keeps only ask.
    assert got["quarantine"] == [{"from": "main", "to": "sora", "allow": ["ask"], "askFirst": False}]
    assert got["loses"] == {"out": 1, "trimmed": 1}
    for k, v in got.items():
        if isinstance(v, list):
            assert parse_links(v)[1] == "", k


def test_the_page_writes_each_key_in_one_function_only():
    """writeLinks and writeQuarantine are the only writes, so the map (M9)
    and the table cannot drift apart."""
    from qml_scan import scan
    s = scan(PAGE)
    for key, fn in (("crewLinks", "function writeLinks"), ("crewQuarantine", "function writeQuarantine")):
        found = [s.handler_of(m.start()) for m in re.finditer(r'\bput\("' + key + '"', s.nocomment)]
        assert found == [fn], (key, found)


def _body(src: str, name: str) -> str:
    body = src[src.index(f"function {name}("):]
    return body[:body.index("\n  }")]


def test_quarantine_is_written_before_the_links_it_trims():
    """applyChecked is where both are written; the quarantine goes first, so
    the daemon holds the agent apart before its links change."""
    body = _body(PAGE.read_text(), "applyChecked")
    assert body.index("writeQuarantine(") < body.index("writeLinks(")
    assert "quarantine.concat([id])" in _body(PAGE.read_text(), "quarantineAgent")


# --- M9: nothing is saved that the daemon's validator did not take ----------------------

def test_the_two_writes_are_reached_only_from_what_the_validator_took():
    """writeLinks and writeQuarantine are called from applyChecked alone;
    applyChecked from checked() alone, which reads `agentvoice crew check`'s
    answer; and the only process the page starts with that command is the
    checker. So the map, the table and anything added later save only a
    list the daemon's own validator accepted."""
    from qml_scan import scan
    s = scan(PAGE)
    for fn, caller in (("writeLinks", "function applyChecked"), ("writeQuarantine", "function applyChecked"),
                       ("applyChecked", "function checked"), ("checked", None)):
        calls = [m.start() for m in re.finditer(r"\b(?:page\.)?" + fn + r"\(", s.nocomment)
                 if not s.nocomment[max(0, m.start() - 9):m.start()].endswith("function ")]
        where = [s.handler_of(i) for i in calls]
        if caller:
            assert where == [caller] * len(where) and where, (fn, where)
        else:
            assert len(calls) == 1, (fn, where)
    checker = s.nocomment[s.nocomment.index("id: checker"):]
    checker = checker[:checker.index("\n  }")]
    assert 'command: ["agentvoice", "crew", "check"]' in checker
    assert "page.checked(h, checker.out, checker.code)" in checker
    assert s.nocomment.count('"crew", "check"') == 1


def test_every_edit_goes_through_commit():
    """Each edit the map or the table makes builds both lists and hands
    them to commit(); none writes, or queues, by itself."""
    src = PAGE.read_text()
    for name in ("quarantineAgent", "releaseAgent", "linkEveryone", "removeLink", "addLink",
                 "setAbility", "setAskFirst", "addReverse", "clearUnreadable"):
        body = _body(src, name)
        assert "commit(" in body, name
        assert "put(" not in body and "page.queue" not in body, name
    # And the controls reach the edits, never the writes.
    from qml_scan import scan
    ui = scan(PAGE).nocomment
    ui = ui[ui.index("PageHeader {"):]
    assert "writeLinks(" not in ui and "writeQuarantine(" not in ui and "put(" not in ui


def test_a_refused_check_drops_every_edit_built_on_it():
    body = _body(PAGE.read_text(), "refused")
    assert "page.queue = []" in body and "Not saved" in body
    checked = _body(PAGE.read_text(), "checked")
    # Anything but {"ok": true, both lists} is a refusal: an empty answer, a
    # crash, a non-JSON line.
    assert "d.ok !== true" in checked and "refused(" in checked
    # A checker that never started says so, and saves nothing.
    src = PAGE.read_text()
    proc = src[src.index("id: checker"):]
    assert "!launched" in proc[:proc.index("stdout:")] and "page.refused(" in proc[:proc.index("stdout:")]


KNOWN = ["main", "sora", "hazel"]


def test_the_validator_takes_a_good_pair_and_normalises_it():
    got, why = crew_links.check_write([link("main", "sora", ["pass", "ask"])], ["hazel"], KNOWN)
    assert why == ""
    assert got == {"crewLinks": [{"from": "main", "to": "sora", "allow": ["ask", "pass"], "askFirst": False}],
                   "crewQuarantine": ["hazel"]}
    assert crew_links.check_write([], [], KNOWN) == ({"crewLinks": [], "crewQuarantine": []}, "")


@pytest.mark.parametrize("links,q,needle", [
    ([link("main", "sora"), link("main", "sora", ["delegate"])], [], "repeats a link"),
    ([link("sora", "sora")], [], "itself"),
    ([link("main", "nobody")], [], "nobody, which is no agent here now"),
    ([link("ghost", "main")], [], "ghost, which is no agent here now"),
    ([link("main", "hazel", ["ask", "message"])], ["hazel"], "only ask and delegate go in"),
    ([link("main", "hazel", ["pass"])], ["hazel"], "only ask and delegate go in"),
    ([link("hazel", "main", ["ask"])], ["hazel"], "quarantined and so starts nothing"),
    ([link("hazel", "main", [])], ["hazel"], "quarantined and so starts nothing"),
    ([link("main", "sora")] * 0 + [link(f"a{i}", f"b{i}") for i in range(705)], [], "more than 704"),
    ("all", [], "not a list"),
    ([link("main", "sora", ["fly"])], [], "no link can"),
    ([], ["nobody"], "the quarantine names nobody"),
    ([], "hazel", "not a list"),
    ([], ["Hazel"], "not an agent id"),
    ([], ["hazel", "hazel"], "names an agent twice"),
], ids=["duplicate", "self", "unknown-to", "unknown-from", "message-into-q", "pass-into-q",
        "out-of-q", "empty-out-of-q", "oversize", "not-a-list", "unknown-ability",
        "unknown-quarantine", "quarantine-not-a-list", "quarantine-bad-id", "quarantine-twice"])
def test_the_validator_refuses_and_says_why(links, q, needle):
    got, why = crew_links.check_write(links, q, KNOWN)
    assert got is None and needle in why, why


def test_an_id_left_by_a_rename_is_refused_unless_it_was_already_saved():
    """An agent saved without an id takes its id from its wake phrase, so a
    rename changes it: a link written to the old id is refused, while one
    already saved naming it (which matches nothing) does not block every
    other edit until it is deleted."""
    stale = link("main", "sora")
    known = ["main", "sky", "hazel"]          # Sora renamed Sky
    assert crew_links.check_write([stale], [], known)[0] is None
    got, why = crew_links.check_write([stale, link("main", "hazel")], [], known, saved_links=[stale])
    assert why == "" and len(got["crewLinks"]) == 2
    # It may narrow as saved, never widen: the id could come back, and a
    # link to it would then carry what was added (Codex review of M9).
    wide = link("main", "sora", ["ask", "pass"], askFirst=True)
    assert crew_links.check_write([link("main", "sora", ["pass"], askFirst=True)], [], known, saved_links=[wide])[1] == ""
    assert crew_links.check_write([link("main", "sora", [])], [], known, saved_links=[stale])[1] == ""
    assert crew_links.check_write([link("main", "sora", ["delegate"])], [], known, saved_links=[stale])[0] is None
    assert crew_links.check_write([link("main", "sora", ["ask"])], [], known, saved_links=[wide])[0] is None, \
        "dropping ask-first widens it"
    # A new link to the same old id is not carried over.
    assert crew_links.check_write([link("hazel", "sora")], [], known, saved_links=[stale])[0] is None
    # The quarantine the same way.
    assert crew_links.check_write([], ["sora"], known)[0] is None
    assert crew_links.check_write([], ["sora"], known, saved_quarantine=["sora"])[1] == ""
    # Saved lists that cannot be read carry nothing over.
    assert crew_links.check_write([stale], [], known, saved_links="junk")[0] is None


def test_what_the_validator_takes_the_daemon_reads_the_same():
    raw = [link("main", "sora", ["delegate", "ask"], askFirst=True), link("sora", "hazel", ["ask"])]
    got, _ = crew_links.check_write(raw, ["hazel"], KNOWN)
    crew = Crew.from_raw(got["crewLinks"], got["crewQuarantine"])
    want = Crew.from_raw(raw, ["hazel"])
    for a in KNOWN:
        for b in KNOWN:
            assert crew.abilities(a, b) == want.abilities(a, b)
            assert crew.asks_first(a, b) == want.asks_first(a, b)


class _Cfg:
    def __init__(self, agents=("sora", "hazel"), links=None, quarantine=None, readable=True):
        self._agents = [{"id": a} for a in agents]
        self._vals = {"crewLinks": links if links is not None else [],
                      "crewQuarantine": quarantine if quarantine is not None else []}
        self._readable = readable

    def settings_readable(self):
        return self._readable

    def all_agents(self):
        return self._agents

    def __getitem__(self, key):
        return self._vals[key]

    def saved(self, key):               # Config.saved: what stands in the file
        return self._vals[key]


def _crew_cli(line, cfg=None, args=("check",)):
    import io

    import collab
    out, err = io.StringIO(), io.StringIO()
    code = collab.cli_crew(list(args), io.StringIO(line), out, err, cfg=cfg or _Cfg())
    return code, out.getvalue(), err.getvalue()


def test_crew_check_says_yes_with_the_normalised_lists():
    code, out, _ = _crew_cli(json.dumps({"crewLinks": [link("sora", "main", ["pass", "ask"])],
                                         "crewQuarantine": []}) + "\n")
    assert code == 0
    assert json.loads(out) == {"ok": True, "crewLinks": [{"from": "sora", "to": "main", "allow": ["ask", "pass"],
                                                          "askFirst": False}], "crewQuarantine": []}


@pytest.mark.parametrize("line,cfg,needle", [
    ("", None, "not JSON"),
    ("not json\n", None, "not JSON"),
    ('["crewLinks"]\n', None, "not the two crew lists"),
    ('{"crewLinks": []}\n', None, "not the two crew lists"),
    ('{"crewLinks": [], "crewQuarantine": [], "more": 1}\n', None, "not the two crew lists"),
    ('{"crewLinks": [], "crewQuarantine": []}\n', _Cfg(readable=False), "can't be read"),
    (json.dumps({"crewLinks": [link("main", "zed")], "crewQuarantine": []}) + "\n", None, "zed"),
    ('{"crewLinks": [' + ",".join(['{"from": "main", "to": "sora", "allow": []}'] * 8000) + '], "crewQuarantine": []}\n',
     None, "too long"),
    # Nested past the parser's recursion limit, under the size limit: a
    # refusal either way, never a traceback (Codex review of M9).
    ("[" * 30000 + "]" * 30000 + "\n", None, "not"),
], ids=["empty", "not-json", "a-list", "one-key", "extra-key", "unreadable", "unknown-id", "too-long",
        "nested-deep"])
def test_crew_check_refuses_on_stdout_and_exits_1(line, cfg, needle):
    code, out, _ = _crew_cli(line, cfg)
    d = json.loads(out)
    assert code == 1 and d["ok"] is False and needle in d["why"], d


def test_crew_check_checks_against_what_is_saved():
    stale = link("main", "gone")
    line = json.dumps({"crewLinks": [stale], "crewQuarantine": []}) + "\n"
    assert _crew_cli(line)[0] == 1
    assert _crew_cli(line, _Cfg(links=[stale]))[0] == 0


def test_crew_check_takes_only_check():
    for args in ((), ("set",), ("check", "extra")):
        code, out, err = _crew_cli("{}\n", args=args)
        assert code == 2 and out == "" and "usage" in err


def test_agentvoice_crew_check_runs_the_daemons_validator(tmp_path):
    """Through bin/agentvoice, as the page runs it: stdin in, JSON out, no
    daemon needed and nothing written."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
           "XDG_RUNTIME_DIR": str(tmp_path / "run"), "PYTHONDONTWRITEBYTECODE": "1",
           "AGENTVOICE_PYTHON": __import__("sys").executable}
    ok = subprocess.run([str(ROOT / "bin" / "agentvoice"), "crew", "check"], env=env, text=True,
                        input='{"crewLinks": [], "crewQuarantine": []}\n', capture_output=True, timeout=30)
    assert ok.returncode == 0 and json.loads(ok.stdout)["ok"] is True, ok.stderr
    no = subprocess.run([str(ROOT / "bin" / "agentvoice"), "crew", "check"], env=env, text=True,
                        input=json.dumps({"crewLinks": [link("main", "sora")], "crewQuarantine": []}) + "\n",
                        capture_output=True, timeout=30)
    assert no.returncode == 1 and "sora" in json.loads(no.stdout)["why"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [], "it wrote nothing"


@needs_node
def test_the_page_trims_for_quarantine_and_the_validator_takes_every_edit():
    """Every edit the page can make, from every starting list, trimmed as
    commit() trims it, is a pair the validator accepts -- so neither the
    map nor the table is refused for something the person did not do."""
    for links_raw, q_raw in CASES[:4]:
        q = parse_quarantine(q_raw)[0]
        q = sorted(q) if q is not None else None
        if q is None or parse_links(links_raw)[0] is None:
            continue
        got = page_js(f"""
          var q = {json.dumps(q)}, ids = ["main", "sora", "hazel"], out = [];
          page.quarantine = q;
          var edits = [copyLinks(), everyoneLinks(ids)];
          for (var i = 0; i < ids.length; i++) for (var j = 0; j < ids.length; j++) {{
            edits.push(withLink(ids[i], ids[j])); edits.push(withoutLink(ids[i], ids[j]));
            edits.push(withReverse(ids[i], ids[j])); edits.push(withAskFirst(ids[i], ids[j], true));
            for (var k = 0; k < page.abilities.length; k++) edits.push(withAbility(ids[i], ids[j], page.abilities[k], true));
          }}
          for (var e = 0; e < edits.length; e++) out.push(trimmed(edits[e], q));
          // quarantineAgent never quarantines an agent twice.
          for (var h = 0; h < ids.length; h++) out.push(trimmed(linksQuarantining(ids[h]), q.indexOf(ids[h]) < 0 ? q.concat([ids[h]]) : q));
          return out;""", links_raw, q_raw)
        for i, edit in enumerate(got):
            extra = [] if i < len(got) - 3 else [KNOWN[i - (len(got) - 3)]]
            held = q + [a for a in extra if a not in q]
            assert crew_links.check_write(edit, held, KNOWN)[1] == "", (links_raw, q, edit)


@needs_node
def test_the_reverse_copies_the_link_the_other_way_and_only_once():
    start = [link("main", "sora", ["ask", "pass"], askFirst=True), link("sora", "hazel", ["ask"]),
             link("hazel", "sora", ["message"])]
    got = page_js("""return { rev: withReverse("main", "sora"), again: withReverse("sora", "hazel"),
                             none: withReverse("main", "hazel"),
                             trim: trimmed([{from: "main", to: "sora", allow: ["ask", "message"], askFirst: false},
                                            {from: "sora", to: "main", allow: ["ask"], askFirst: true}], ["sora"]) };""",
                  start, [])
    norm = parse_links(start)[0]
    assert got["rev"] == norm + [{"from": "sora", "to": "main", "allow": ["ask", "pass"], "askFirst": True}]
    assert got["again"] == norm and got["none"] == norm
    assert got["trim"] == [{"from": "main", "to": "sora", "allow": ["ask"], "askFirst": False}]


@needs_node
@pytest.mark.parametrize("text,want", [
    ('{"version": 1, "spots": {"main": {"x": 0.5, "y": 0.25}}}', {"main": {"x": 0.5, "y": 0.25}}),
    ('{"spots": {"main": {"x": 1.5, "y": 0.2}, "Bad": {"x": 0.1, "y": 0.1}, "ok": {"x": 0, "y": 1}}}',
     {"ok": {"x": 0, "y": 1}}),
    ('{"spots": {"main": {"x": "0.5", "y": 0.2}, "sora": [0.1, 0.2]}}', {}),
    ('{"spots": [1, 2]}', {}),
    ("not json", {}),
    ("", {}),
    ('{"spots": {"main": {"x": 0.1, "y": 0.1}}}' + " " * 70000, {}),
])
def test_the_layout_file_is_read_as_positions_or_not_at_all(text, want):
    assert page_js(f"return parseLayout({json.dumps(text)});", [], []) == want


def test_the_daemon_never_reads_the_map_layout():
    """Where the boxes sit is the page's alone: no daemon module, script or
    installer names the file, so dragging a box can never change a
    decision."""
    hits = []
    for path in list((ROOT / "daemon").rglob("*.py")) + list((ROOT / "bin").iterdir()) + [ROOT / "install.sh"]:
        if path.is_file() and "crew-layout" in path.read_text(errors="replace"):
            hits.append(str(path.relative_to(ROOT)))
    # The one exception moves a renamed agent's box, with the service
    # stopped; nothing the daemon runs imports it.
    assert hits == ["daemon/rename_ids.py"]
    for path in (ROOT / "daemon").rglob("*.py"):
        assert "import rename_ids" not in path.read_text(), path
    src = PAGE.read_text()
    assert '"/agentvoice/crew-layout.json"' in src and "XDG_STATE_HOME" in src
    assert "crew-layout" not in (ROOT / "manifest.json").read_text()


def test_the_map_draws_with_the_crew_edge_and_hands_drops_to_the_page():
    from qml_scan import scan
    s = scan(PAGE).nocomment
    assert "CrewEdge {" in s and "drag.target: node" in s and "preventStealing: true" in s
    # A drop into the zone only asks: quarantine itself comes from the
    # confirm (test_confirms holds quarantineAgent to onConfirmed).
    dropped = _body(PAGE.read_text(), "dropped")
    assert "quarantineAgent(" not in dropped and "pendingQuarantine = id" in dropped
    assert "releaseAgent(id)" in dropped


def test_the_send_sheet_will_not_send_into_quarantine():
    """The sheet says why and keeps Send greyed; send() refuses too, for an
    Enter that reaches it some other way. The daemon refuses it anyway."""
    from qml_scan import scan
    s = scan(ROOT / "ui" / "SendSheet.qml")
    send = s.src[s.src.index("function send()"):]
    send = send[:send.index("\n  }")]
    assert 'sheet.denied !== ""' in send.split("\n")[1]
    button = s.src[s.src.index('text: sheet.sending ? "Sending…" : "Send"'):]
    assert 'sheet.denied === ""' in button[:button.index("onClicked")]
    q = s.src[s.src.index("function quarantined("):]
    q = q[:q.index("\n  }")]
    assert "!Array.isArray(q) ||" in q, "an unreadable list denies"


# --- the page's save queue, run in node (M9, and Codex review pass 1) -------------------

QUEUE_FUNCTIONS = ["trimmed", "isAppLike", "byteLength", "checkBody", "tooLong", "savedPair", "rawOf", "crewSettling",
                   "commit", "nextCheck", "checked", "refused",
                   "applyChecked", "writeLinks", "writeQuarantine", "writeLossNote", "trimLosses", "lossWords"]


def queue_js(calls: str, cfg: dict, apps=(), held=(), extra=()) -> object:
    """The page's commit -> check -> apply path against a fake overlay whose
    put() records each write and applies it, and a fake checker that only
    records what it was asked to run. `calls` drives it and returns a value."""
    from test_agents_page import function_source, run_js
    fns = "\n".join(function_source(PAGE, n) for n in list(dict.fromkeys(list(QUEUE_FUNCTIONS) + list(extra))))
    canon = function_source(ROOT / "Settings.qml", "crewCanon")
    script = f"""
{canon}
var writes = [], runs = [];
var page = {{ abilities: ["ask", "delegate", "message", "pass"], intoQuarantine: ["ask", "delegate"], queue: [], saveNote: "", expectSaved: "",
              intoApp: {json.dumps(page_const("intoApp"))}, writeMax: {page_const("writeMax")},
              checkMax: {page_const("checkMax")}, appIds: {json.dumps(sorted(apps))}, heldIds: {json.dumps(sorted(held))},
              pendingQuarantine: "", lastAction: "",
              s: {{ cfg: {json.dumps(cfg)}, crewCanon: crewCanon, crewOwnWrite: function() {{}}, store: {{ pending: {{}} }},
                    put: function(k, v) {{ writes.push([k, v]); page.s.cfg[k] = v }} }} }};
var checker = {{ running: false, head: null, launched: false, pending: "", out: "", gotOut: false,
                gotExit: false, code: -1 }};
Object.defineProperty(checker, "running", {{ get: function() {{ return this._r || false }},
  set: function(v) {{ this._r = v; if (v) runs.push(JSON.parse(this.pending)) }} }});
{fns}
function labelOf(id) {{ return id.charAt(0).toUpperCase() + id.slice(1) }}
function endLabel(e) {{ return e.indexOf("team:") === 0 ? e.slice(5) : labelOf(e) }}
page.trimmed = trimmed; page.nextCheck = nextCheck; page.refused = refused; page.crewSettling = crewSettling;
// The checker finishing: what the process printed and its exit status.
function finish(out, code) {{
  var h = checker.head; checker.running = false; checker.head = null;
  checked(h, out, code); nextCheck();
}}
function yes() {{ var r = runs[runs.length - 1]; return JSON.stringify({{ ok: true, crewLinks: r.crewLinks, crewQuarantine: r.crewQuarantine }}) }}
process.stdout.write(JSON.stringify((function() {{ {calls} }})()));
"""
    return run_js(script)


L1 = [link("main", "sora", ["ask"])]


@needs_node
def test_two_quick_edits_are_checked_and_saved_in_order():
    got = queue_js("""
      commit([{from: "main", to: "sora", allow: ["ask"], askFirst: false}], [], "one");
      commit([{from: "main", to: "sora", allow: ["ask", "pass"], askFirst: false}], [], "two");
      var before = runs.length;
      finish(yes(), 0);              // the first answer starts the second check
      var between = runs.length;
      finish(yes(), 0);
      return { before: before, between: between, runs: runs.length, writes: writes, queue: page.queue.length, note: page.saveNote };""",
                   {})
    assert got["before"] == 1 and got["between"] == 2 and got["runs"] == 2
    assert [w[1][0]["allow"] for w in got["writes"]] == [["ask"], ["ask", "pass"]]
    assert got["queue"] == 0 and got["note"] == ""


@needs_node
def test_a_check_that_prints_yes_and_fails_saves_nothing():
    got = queue_js("""
      commit([{from: "main", to: "sora", allow: ["ask"], askFirst: false}], [], "one");
      commit([], [], "two");
      finish(yes(), 1);
      return { writes: writes, queue: page.queue.length, note: page.saveNote, runs: runs.length };""", {})
    assert got["writes"] == [] and got["queue"] == 0 and got["runs"] == 1
    assert got["note"].startswith("Not saved: the crew links could not be checked")


@needs_node
def test_a_refusal_says_why_and_drops_what_was_built_on_it():
    got = queue_js("""
      commit([{from: "main", to: "nobody", allow: ["ask"], askFirst: false}], [], "one");
      commit([], [], "two");
      finish(JSON.stringify({ ok: false, why: "link 1 names nobody" }), 1);
      return { writes: writes, queue: page.queue.length, note: page.saveNote, runs: runs.length };""", {})
    assert got == {"writes": [], "queue": 0, "note": "Not saved: link 1 names nobody.", "runs": 1}


@needs_node
def test_a_change_made_outside_while_saving_is_not_overwritten():
    """Codex review of M9: Hazel released in another window while an edit
    to another link is being checked; the edit, built on the old pair, must
    not put the quarantine back."""
    got = queue_js("""
      commit([{from: "main", to: "sora", allow: ["ask", "delegate"], askFirst: false}], ["hazel"], "chip");
      page.s.cfg.crewQuarantine = [];           // released elsewhere meanwhile
      finish(yes(), 0);
      return { writes: writes, note: page.saveNote, q: page.s.cfg.crewQuarantine };""",
                   {"crewLinks": L1, "crewQuarantine": ["hazel"]})
    assert got["writes"] == [] and got["q"] == []
    assert "changed outside Settings while this was being saved" in got["note"]


@needs_node
def test_quarantine_is_saved_before_the_links_and_unchanged_lists_not_at_all():
    got = queue_js("""
      commit([{from: "sora", to: "main", allow: ["ask", "message"], askFirst: false}], ["main"], "q");
      finish(yes(), 0);
      commit([], ["main"], "unchanged quarantine");
      finish(yes(), 0);
      return writes;""", {"crewLinks": [link("sora", "main", ["ask", "message"])], "crewQuarantine": []})
    assert [w[0] for w in got] == ["crewQuarantine", "crewLinks", "crewLinks"]
    assert got[1][1] == [{"from": "sora", "to": "main", "allow": ["ask"], "askFirst": False}], "trimmed"
    assert got[2][1] == []


def test_the_queue_moves_on_when_the_checker_exits():
    """The next queued edit starts when the checker process has gone: its
    output ends while it is still running, so starting the next one there
    found it busy and the queue stalled (found from the 8-agent preview)."""
    src = PAGE.read_text()
    proc = src[src.index("id: checker"):]
    on = proc[proc.index("onRunningChanged:"):]
    on = on[:on.index("\n    }\n")]
    assert "Qt.callLater(page.nextCheck)" in on
    assert "checker.head !== null" in _body(src, "nextCheck")


def test_crew_check_refuses_when_the_file_is_not_what_the_page_saw():
    """Codex review of M9, pass 2: the page's copy of the settings can lag
    the file; the check compares the pair the page saw with the file."""
    saved = [link("main", "sora", ["ask"], askFirst=False)]
    cfg = _Cfg(links=saved, quarantine=["hazel"])
    ask = {"crewLinks": [], "crewQuarantine": ["hazel"]}
    same = _crew_cli(json.dumps({**ask, "saved": {"crewLinks": saved, "crewQuarantine": ["hazel"]}}) + "\n", cfg)
    assert same[0] == 0
    for seen in ({"crewLinks": [], "crewQuarantine": ["hazel"]},
                 {"crewLinks": saved, "crewQuarantine": []},
                 {"crewLinks": saved},
                 "everything"):
        code, out, _ = _crew_cli(json.dumps({**ask, "saved": seen}) + "\n", cfg)
        assert code == 1 and "changed outside Settings" in json.loads(out)["why"], seen
    # Key order and JavaScript's 1 for 1.0 are the same list.
    odd = _Cfg(links=[{"to": "sora", "from": "main", "allow": ["ask"], "n": 1.0}])
    seen = {"crewLinks": [{"from": "main", "to": "sora", "allow": ["ask"], "n": 1}], "crewQuarantine": []}
    assert _crew_cli(json.dumps({"crewLinks": [], "crewQuarantine": [], "saved": seen}) + "\n", odd)[0] == 0


@needs_node
def test_the_page_sends_what_it_saw_and_waits_for_its_own_write():
    got = queue_js("""
      page.s.store.pending = { crewQuarantine: ["x"], voice: "y" };
      commit([], [], "one");
      var whileBusy = runs.length;
      page.s.store.pending = { voice: "y" }; nextCheck();
      return { whileBusy: whileBusy, runs: runs };""",
                   {"crewLinks": L1, "crewQuarantine": []})
    assert got["whileBusy"] == 0
    assert got["runs"] == [{"crewLinks": [], "crewQuarantine": [], "saved": {"crewLinks": L1, "crewQuarantine": []}}]
    src = PAGE.read_text()
    conn = src[src.index("target: page.s.store"):]
    assert "onPendingChanged" in conn[:conn.index("\n  }")] and "page.nextCheck()" in conn[:conn.index("\n  }")]


# --- application agents (G1 items 16 to 21, node EC) ------------------------------------

APPS = frozenset({"files"})          # approved
HELD = frozenset({"web"})            # a manifest waiting for approval
APP_LINE = "Files is an application agent: it can only be asked a question or given a task."


def app_crew(links, q=None, apps=APPS, held=HELD, readable=True):
    return Crew.from_raw(links, [] if q is None else q, readable=readable, apps=apps, held=held)


def test_the_application_sentence_is_the_frozen_one():
    assert crew_links.application_line("File agent") == (
        "File agent is an application agent: it can only be asked a question or given a task.")
    assert crew_links.INTO_APP == ("ask", "delegate")


def test_no_link_into_an_application_agent_refuses_everything():
    crew = app_crew([])
    assert crew.ok and crew.abilities("main", "files") == [] and crew.reached_by("files") == {}
    for ability in ABILITIES:
        why, code = crew_links.refusal(crew, "main", "files", ability, "Files")
        assert why and code == "no-link", ability
    assert "no link from you to Files" in crew_links.refusal(crew, "main", "files", "ask", "Files")[0]
    assert "no link from you to Files" in crew_links.refusal(crew, "main", "files", "delegate", "Files")[0]
    # A pass or a message says why it could never go, not that a link is missing.
    for ability in ("pass", "message"):
        assert crew_links.refusal(crew, "main", "files", ability, "Files")[0] == APP_LINE


def test_a_link_allowing_ask_lets_ask_and_refuses_delegate():
    crew = app_crew([link("main", "files", ["ask"])])
    assert crew.allows("main", "files", "ask") and not crew.allows("main", "files", "delegate")
    assert crew_links.refusal(crew, "main", "files", "ask", "Files") == ("", "")
    why, code = crew_links.refusal(crew, "main", "files", "delegate", "Files")
    assert code == "no-link" and "that lets you give a task to Files" in why
    assert crew.reach("main") == {"files": ["ask"]}


def test_pass_and_message_are_refused_with_the_new_sentence_even_when_the_link_lists_them():
    crew = app_crew([link("main", "files", list(ABILITIES))])
    assert crew.abilities("main", "files") == ["ask", "delegate"]
    assert crew.reach("main") == {"files": ["ask", "delegate"]}
    assert crew.reached_by("files") == {"main": ["ask", "delegate"]}
    for ability in ("ask", "delegate"):
        assert crew_links.refusal(crew, "main", "files", ability, "Files") == ("", "")
    for ability in ("pass", "message"):
        assert not crew.allows("main", "files", ability)
        why, code = crew_links.refusal(crew, "main", "files", ability, "Files")
        assert why == APP_LINE and code in crew_links.CODES
    # Every tool's ability, as the crew server asks it.
    assert [t for t, a in crew_links.TOOL_ABILITY.items() if crew.allows("main", "files", a)] == \
        ["ask_agent", "delegate"]


def test_a_link_out_of_an_application_agent_grants_nothing():
    links = [link("files", "main", list(ABILITIES)), link("files", "sora", ["ask"]),
             link("main", "sora", ["ask"])]
    crew = app_crew(links)
    assert crew.abilities("files", "main") == [] and crew.abilities("files", "sora") == []
    assert crew.reach("files") == {} and not crew.starts_anything("files")
    assert crew.reached_by("main") == {} and crew.reached_by("sora") == {"main": ["ask"]}
    for ability in ABILITIES:
        why, code = crew_links.refusal(crew, "files", "main", ability, "Main")
        assert code == "no-link" and why.startswith("You are an application agent"), ability
    # Nor out of another application agent into one.
    crew = app_crew([link("files", "docs", ["ask"])], apps={"files", "docs"})
    assert crew.abilities("files", "docs") == [] and not crew.starts_anything("files")


def test_a_quarantined_caller_and_unreadable_settings_still_refuse_first():
    """The two refusals before M8's links are looked at come first and say
    exactly what they said before application agents, whoever the target."""
    links = [link("main", "files", ["ask", "delegate"]), link("files", "main", ["ask"]),
             link("main", "sora", ["ask"])]
    for frm, to in (("main", "files"), ("files", "main"), ("main", "web"), ("main", "sora")):
        for ability in ABILITIES:
            for q in (["main"], ["files"]):
                if frm not in q:
                    continue
                with_apps = crew_links.refusal(app_crew(links, q), frm, to, ability, "X")
                without = crew_links.refusal(Crew.from_raw(links, q), frm, to, ability, "X")
                assert with_apps == without and with_apps[1] == "quarantined", (frm, to, ability, q)
                assert with_apps[0].startswith("You are quarantined")
            for crew_a, crew_b in ((app_crew(links, readable=False),
                                    Crew.from_raw(links, [], readable=False)),
                                   (app_crew("broken"), Crew.from_raw("broken", [])),
                                   (app_crew(links, q="x"), Crew.from_raw(links, "x"))):
                got = crew_links.refusal(crew_a, frm, to, ability, "X")
                assert got == crew_links.refusal(crew_b, frm, to, ability, "X")
                assert got[1] == "crew-unreadable" and crew_a.abilities(frm, to) == []
    # Today's sentence for a linked target in quarantine comes before
    # anything about application agents (adversarial review of 109e67f).
    raw = [link("files", "sora", ["pass"])]
    for ability in ("message", "pass"):          # what today's quarantine sentence is for
        assert crew_links.refusal(app_crew(raw, ["sora"]), "files", "sora", ability, "Sora") == \
            crew_links.refusal(Crew.from_raw(raw, ["sora"]), "files", "sora", ability, "Sora")
    assert crew_links.refusal(app_crew(raw, ["sora"]), "files", "sora", "pass", "Sora")[1] == "quarantined"
    # So does the validator's quarantined-source check, before "waiting".
    why = crew_links.check_write([link("main", "web")], ["main"], ["main", "web"], held={"web"})[1]
    assert "quarantined and so starts nothing" in why, why
    why = crew_links.check_write([link("main", "web", ["pass"])], ["web"], ["main", "web"], held={"web"})[1]
    assert "which is quarantined: only ask and delegate go in" in why, why
    # A quarantined application agent hears it is quarantined, not that it
    # is an application agent: quarantine is looked at first.
    why, code = crew_links.refusal(app_crew(links, ["files"]), "files", "main", "ask", "Main")
    assert code == "quarantined" and why.startswith("You are quarantined")
    # Into an application agent that is also quarantined: the narrower of both.
    crew = app_crew([link("main", "files", list(ABILITIES))], ["files"])
    assert crew.abilities("main", "files") == ["ask", "delegate"]
    assert crew_links.refusal(crew, "main", "files", "pass", "Files")[1] == "quarantined"


def test_an_id_that_is_not_an_approved_application_agent_gets_none_of_this():
    everything = list(ABILITIES)
    links = [link("main", "sora", everything), link("sora", "main", everything),
             link("main", "file", everything), link("main", "files-2", everything),
             link("main", "web", everything), link("web", "main", everything)]
    crew = app_crew(links)
    # A voice agent, and ids that only look like the approved one: today's rule.
    for frm, to in (("main", "sora"), ("sora", "main"), ("main", "file"), ("main", "files-2")):
        assert crew.abilities(frm, to) == everything, (frm, to)
        assert crew_links.refusal(crew, frm, to, "pass", "X") == ("", "")
    assert not crew.is_application("sora") and not crew.is_application("file")
    # A manifest waiting for approval: its links count for nothing, both
    # ways, and every refusal says it is waiting (G1 item 16), link or not.
    assert crew.abilities("main", "web") == [] and crew.abilities("web", "main") == []
    assert crew.is_application("web") and "web" not in crew.reach("main")
    bare = app_crew([])
    for c in (crew, bare):
        for ability in ABILITIES:
            why, code = crew_links.refusal(c, "main", "web", ability, "Web")
            assert code == "no-link" and why == crew_links.held_line("Web"), ability
            why, code = crew_links.refusal(c, "web", "main", ability, "Main")
            assert code == "no-link" and why.startswith("You are waiting for the person to approve you")
    # An id given as both approved and waiting is waiting.
    both = app_crew([link("main", "files", everything)], apps={"files"}, held={"files"})
    assert both.abilities("main", "files") == [] and both.apps == frozenset()


def test_links_come_back_as_they_were_when_the_manifest_is_approved_again():
    links = [link("main", "files", ["ask", "delegate"], askFirst=True)]
    waiting = app_crew(links, apps=(), held={"files"})
    assert waiting.abilities("main", "files") == [] and waiting.asks_first("main", "files")
    again = app_crew(links, apps={"files"}, held=())
    assert again.abilities("main", "files") == ["ask", "delegate"] and again.asks_first("main", "files")


def test_with_no_application_agent_every_rule_is_todays():
    """What keeps the Crew map page's copy, which knows nothing of
    application agents yet, in step with this one."""
    ids = ["main", "sora", "hazel"]
    for links_raw, q_raw in CASES:
        old, new = Crew.from_raw(links_raw, q_raw), Crew.from_raw(links_raw, q_raw, apps=(), held=())
        assert (old.ok, old.links, old.quarantined) == (new.ok, new.links, new.quarantined)
        for a in ids:
            for b in ids:
                assert old.abilities(a, b) == new.abilities(a, b)
                for ability in ABILITIES:
                    assert crew_links.refusal(old, a, b, ability, "X") == \
                        crew_links.refusal(new, a, b, ability, "X")
    assert everyone(ids, apps=()) == everyone(ids)
    assert crew_links.links_max() == crew_links.LINKS_MAX == 704


def test_link_everyone_links_no_application_agent():
    ids = ["main", "files", "sora", "web", "hazel"]
    got = everyone(ids, apps=APPS, held=HELD)
    assert got == everyone(["main", "sora", "hazel"])
    assert not any(e["from"] in APPS | HELD or e["to"] in APPS | HELD for e in got)
    assert crew_links.check_write(got, [], ids, apps=APPS, held=HELD)[1] == ""
    # Each set on its own is left out too, and a one-shot iterator works.
    assert everyone(ids, held=HELD) == everyone(["main", "files", "sora", "hazel"])
    assert everyone(ids, apps=(a for a in APPS), held=iter(HELD)) == got


def _boom():
    yield "files"
    raise RuntimeError("the manifests went away mid-read")


#: What a caller might hand in by mistake for a set of ids, each made fresh
#: per use. Each would match no link id and so switch every rule off for the
#: agent it meant.
NOT_IDS = {
    "str": lambda: "files", "bytes": lambda: b"files", "bytearray": lambda: bytearray(b"files"),
    "memoryview": lambda: memoryview(b"files"), "int": lambda: 3,
    "pairs": lambda: [("files", "fp123")], "items": lambda: {"files": {"approved": True}}.items(),
    "padded": lambda: [" files"], "capitalised": lambda: ["Files"], "empty-id": lambda: {""},
    "none-member": lambda: [None], "mixed": lambda: ["files", 3], "raises-mid-read": _boom,
}


@pytest.mark.parametrize("name", list(NOT_IDS))
def test_ids_that_are_not_agent_ids_close_the_crew_rather_than_vanish(name):
    """Settings readable, `apps` or `held` not a collection of agent ids: a
    Crew that allows nothing, says why, and calls every id an application
    agent -- never an exception the caller must remember to catch, and never
    "no application agents"."""
    everything = [link("main", "files", list(ABILITIES)), link("files", "main", list(ABILITIES)),
                  link("main", "sora", ["ask"])]
    for key in ("apps", "held"):
        crew = Crew.from_raw(everything, [], **{key: NOT_IDS[name]()})
        assert not crew.ok and "application agent ids" in crew.why, key
        # Letters, bytes and numbers are not taken as a list at all.
        if name in ("str", "bytes", "bytearray", "memoryview", "int"):
            assert "not a list of agent ids" in crew.why, crew.why
        assert crew.reach("main") == {} and crew.is_application("main") and crew.is_application("sora")
        why, code = crew_links.refusal(crew, "main", "files", "pass", "Files")
        assert code == "crew-unreadable" and "application agent ids" in why
        direct = Crew(parse_links(everything)[0], frozenset(), **{key: NOT_IDS[name]()})
        assert not direct.ok and direct.reach("main") == {}


@pytest.mark.parametrize("name", list(NOT_IDS))
def test_the_validator_and_link_everyone_refuse_ids_that_are_not_agent_ids(name):
    raw = [link("main", "files", list(ABILITIES))]
    for key in ("apps", "held"):
        got, why = crew_links.check_write(raw, [], APP_KNOWN + ["files"], **{key: NOT_IDS[name]()})
        assert got is None and "application agent ids" in why, key
        with pytest.raises(TypeError):
            everyone(["main", "files"], **{key: NOT_IDS[name]()})
        with pytest.raises(TypeError):
            crew_links.links_max(**{key: NOT_IDS[name]()})


def test_unreadable_settings_say_so_first_even_with_bad_ids():
    for crew in (Crew.from_raw([], [], readable=False, apps="files"),
                 Crew.from_raw([], [], readable=False, held=[("web", "fp")])):
        assert not crew.ok and crew.why == "the settings could not be read"
        why, code = crew_links.refusal(crew, "main", "files", "ask", "Files")
        assert code == "crew-unreadable" and "the settings could not be read" in why
    # A broken list says what it says without application agents.
    crew = Crew.from_raw("broken", [], held="web")
    assert not crew.ok and crew_links.refusal(crew, "main", "web", "ask", "Web")[1] == "crew-unreadable"


def test_one_shot_iterators_are_read_once_and_used_for_everything():
    """from_raw reads `apps` and `held` once, for the limit and for the
    rules alike: a generator used up by the limit left no application agent
    (adversarial review of 109e67f)."""
    into = [link("main", "files", list(ABILITIES))]
    out = [link("web", "main", list(ABILITIES))]
    crew = Crew.from_raw(into, [], apps=(a for a in ["files"]))
    assert crew.ok and crew.is_application("files") and crew.abilities("main", "files") == ["ask", "delegate"]
    assert crew_links.refusal(crew, "main", "files", "pass", "Files")[0] == APP_LINE
    crew = Crew.from_raw(out, [], held=map(str, ["web"]))
    assert crew.ok and crew.abilities("web", "main") == []
    assert crew_links.refusal(crew, "web", "main", "pass", "Main")[0]
    # The limit from the same snapshot.
    big = [link("main", f"x{i}") for i in range(129)]
    assert Crew.from_raw(big, [], apps=iter(["files"])).ok
    # The validator too.
    assert crew_links.check_write(into, [], APP_KNOWN, apps=(a for a in ["files"]))[0] is None
    assert crew_links.check_write(out, [], APP_KNOWN, saved_links=out, held=iter(["web"]))[0] is None


def test_the_ids_are_kept_when_the_crew_lists_cannot_be_read():
    """A pass the person starts asks is_application, not the links: a
    broken crewLinks must not make an application agent look like a voice
    agent that may take a whole conversation."""
    for crew in (app_crew("broken"), app_crew([], readable=False)):
        assert not crew.ok and crew.is_application("files") and crew.is_application("web")
        assert not crew.is_application("sora")


def test_the_link_limit_is_a_flat_704_whatever_agents_there_are():
    assert crew_links.LINKS_MAX == crew_links.LINKS_WITH_APPS_MAX == 704 == 128 + 9 * 64
    for kw in ({}, {"apps": {"files"}}, {"held": {"web"}}):
        assert crew_links.links_max(**kw) == 704
    over_128 = [link("main", f"x{i}") for i in range(129)]
    at_704 = [link(f"a{i // 64}", f"x{i % 64}") for i in range(704)]
    over_704 = at_704 + [link("main", "files")]
    for kw in ({}, {"apps": APPS}, {"held": {"web"}}):
        assert Crew.from_raw(over_128, [], **kw).ok and Crew.from_raw(at_704, [], **kw).ok
        crew = Crew.from_raw(over_704, [], **kw)
        assert not crew.ok and "more than 704" in crew.why
    assert parse_links(over_128)[1] == "" and parse_links(over_704)[0] is None
    known = ["main"] + [f"x{i}" for i in range(129)] + [f"a{i}" for i in range(11)]
    assert crew_links.check_write(over_128, [], known)[1] == ""
    assert "more than 704" in crew_links.check_write(over_704, [], known, apps=APPS)[1]
    assert "more than 704" in crew_links.check_write(over_704, [], known)[1]


APP_KNOWN = ["main", "sora", "hazel"]      # the voice agents; `files` is approved, `web` waits


def test_the_validator_knows_approved_application_agents_and_takes_ask_and_delegate():
    raw = [link("main", "files", ["delegate", "ask"], askFirst=True), link("sora", "files", ["ask"])]
    got, why = crew_links.check_write(raw, [], APP_KNOWN, apps=APPS, held=HELD)
    assert why == "" and got["crewLinks"][0]["allow"] == ["ask", "delegate"]
    # Not known without being given.
    assert "files, which is no agent here now" in crew_links.check_write(raw, [], APP_KNOWN)[1]
    # An approved one may be quarantined; a waiting one is not an agent yet.
    assert crew_links.check_write([], ["files"], APP_KNOWN, apps=APPS)[1] == ""
    assert crew_links.check_write([], ["web"], APP_KNOWN, apps=APPS, held=HELD)[0] is None
    # What it took, the daemon reads the same.
    crew = app_crew(got["crewLinks"])
    assert crew.abilities("main", "files") == ["ask", "delegate"] and crew.asks_first("main", "files")


@pytest.mark.parametrize("links,needle", [
    ([link("files", "main", ["ask"])], "files, which is an application agent and so starts nothing"),
    ([link("files", "main", [])], "files, which is an application agent and so starts nothing"),
    ([link("main", "files", ["ask", "message"])], "lets main leave a message for files, which is an application agent"),
    ([link("main", "files", ["pass"])], "lets main pass this conversation to files, which is an application agent"),
    ([link("main", "web", ["ask"])], "web, which is waiting for approval"),
    ([link("web", "main", ["ask"])], "web, which is waiting for approval"),
], ids=["out", "empty-out", "message-in", "pass-in", "new-into-waiting", "new-out-of-waiting"])
def test_the_validator_refuses_what_an_application_agent_cannot_do(links, needle):
    got, why = crew_links.check_write(links, [], APP_KNOWN, apps=APPS, held=HELD)
    assert got is None and needle in why, why


def test_a_waiting_manifests_links_stay_as_saved_while_other_links_are_edited():
    """Links survive a re-approval: while the manifest waits, the Crew map
    can still save an edit elsewhere with its link carried over as saved or
    narrower, never wider and never out of it."""
    saved = [link("main", "web", ["ask", "delegate"]), link("main", "sora", ["ask"])]
    edit = [link("main", "web", ["ask", "delegate"]), link("main", "sora", ["ask", "pass"])]
    assert crew_links.check_write(edit, [], APP_KNOWN, saved_links=saved, apps=APPS, held=HELD)[1] == ""
    narrower = [link("main", "web", ["ask"])]
    assert crew_links.check_write(narrower, [], APP_KNOWN, saved_links=saved, held=HELD)[1] == ""
    wider = [link("main", "web", ["ask", "delegate", "pass"])]
    assert crew_links.check_write(wider, [], APP_KNOWN, saved_links=wider, held=HELD)[0] is None
    # Carried or not, a link out of a waiting manifest is never written.
    out = [link("web", "main", ["ask"])]
    assert "application agent and so starts nothing" in crew_links.check_write(
        out, [], APP_KNOWN, saved_links=out, held=HELD)[1]
    # A waiting id that a voice agent also claims (G1 item 27) is not known.
    assert crew_links.check_write([link("main", "web")], [], APP_KNOWN + ["web"], held=HELD)[0] is None
    # A saved list over 128 links is fine now: the limit is flat.
    big = [link("main", f"x{i}") for i in range(129)] + [link("main", "web", ["ask"])]
    known = APP_KNOWN + [f"x{i}" for i in range(129)]
    assert crew_links.check_write(big, [], known, saved_links=big, apps=APPS, held=HELD)[1] == ""


def test_the_audit_log_takes_every_application_agent_refusal():
    import audit
    crew = app_crew([link("main", "files", list(ABILITIES)), link("files", "main", ["ask"]),
                     link("main", "web", ["ask"])])
    codes = {crew_links.refusal(crew, f, t, a, "X")[1] for f, t in
             (("main", "files"), ("files", "main"), ("main", "web")) for a in ABILITIES}
    assert codes - {""} <= set(crew_links.CODES) <= audit.REASONS


def test_teams_grant_nothing_and_are_never_read_here():
    """crewTeams is the person's drawing aid (G1 items 20, 21): the module
    that decides who may reach whom does not read it, and is not handed it."""
    import inspect
    src = Path(crew_links.__file__).read_text()
    code = re.sub(r'"""[\s\S]*?"""', "", src)
    assert "crewTeams" not in code and "team" not in code.lower()
    for fn in (Crew.__init__, Crew.from_raw, crew_links.check_write, crew_links.refusal, everyone):
        assert not any("team" in p.lower() for p in inspect.signature(fn).parameters), fn


@pytest.mark.parametrize("apps,held", [(APPS, ()), ((), APPS), (APPS, APPS)],
                         ids=["approved", "waiting", "both"])
@pytest.mark.parametrize("q", [[], ["files"]], ids=["free", "quarantined"])
def test_never_a_pass_or_a_message_in_nor_anything_out_whatever_the_sets(apps, held, q):
    """From the adversarial review of 109e67f: every way of giving the
    sets, with and without quarantine, and abilities spelled oddly."""
    into = app_crew([link("main", "files", list(ABILITIES))], q, apps=apps, held=held)
    for ability in ("pass", "message", "Pass", " pass", "pass_conversation", ""):
        assert not into.allows("main", "files", ability)
        assert crew_links.refusal(into, "main", "files", ability, "Files")[0], ability
    out = app_crew([link("files", "main", list(ABILITIES))], q, apps=apps, held=held)
    for ability in ABILITIES:
        assert crew_links.refusal(out, "files", "main", ability, "Main")[0], ability
    assert out.reach("files") == {} and not out.starts_anything("files")
    # Saved already or not, the validator writes neither.
    for links in ([link("files", "main", list(ABILITIES))], [link("main", "files", list(ABILITIES))]):
        assert crew_links.check_write(links, [], APP_KNOWN, saved_links=links, apps=apps, held=held)[0] is None


# --- Codex re-review of 0c20f91 (fix round 2) ---------------------------------------------

L_ASK = [link("main", "files", ["ask"])]


def test_one_iterator_given_as_both_sets_is_read_once_and_waiting_wins():
    ids = iter(["files"])
    crew = Crew.from_raw(L_ASK, [], apps=ids, held=ids)
    assert crew.ok and crew.held == {"files"} and crew.apps == frozenset()
    assert not crew.allows("main", "files", "ask")
    ids = iter(["files"])
    assert not Crew(L_ASK, frozenset(), apps=ids, held=ids).allows("main", "files", "ask")
    ids = iter(["files"])
    assert crew_links.check_write([link("main", "files", ["ask"])], [], ["main"], apps=ids, held=ids)[0] is None
    ids = iter(["files"])
    assert everyone(["main", "files", "sora"], apps=ids, held=ids) == everyone(["main", "sora"])
    ids = iter(["files"])
    assert crew_links.links_max(ids, ids) == 704


def test_the_validator_says_quarantined_before_waiting_for_an_id_nobody_else_has():
    why = crew_links.check_write(L_ASK, ["main"], ["main"], held=["files"])[1]
    assert "quarantined and so starts nothing" in why, why
    # Not quarantined, the same link waits for the approval.
    assert "waiting for approval" in crew_links.check_write(L_ASK, [], ["main"], held=["files"])[1]


def test_the_quarantine_may_not_name_a_waiting_id_even_one_a_voice_agent_shares():
    got, why = crew_links.check_write([], ["files"], ["files"], held=["files"])
    assert got is None and "waiting for approval" in why, why
    assert crew_links.check_write([], ["files"], ["main"], held=["files"])[0] is None
    # Already saved, it stays.
    assert crew_links.check_write([], ["files"], ["files"], saved_quarantine=["files"], held=["files"])[1] == ""


def test_the_settings_reason_comes_before_the_ids_reason():
    assert Crew.from_raw(None, [], apps=[" FILES "]).why == "crewLinks is not a list"
    assert Crew.from_raw([], "x", held=[" FILES "]).why == "crewQuarantine is not a list"
    # A long list is not called too long because the ids could not be read.
    big = [link("main", f"x{i}") for i in range(200)]
    crew = Crew.from_raw(big, [], apps=[" FILES "])
    assert not crew.ok and "application agent ids" in crew.why
    # With good settings the ids' reason is the one given.
    assert "application agent ids" in Crew.from_raw([], [], apps=[" FILES "]).why


def test_a_str_subclass_or_unhashable_member_closes_and_never_raises():
    BadID = type("BadID", (str,), {"__hash__": None})
    Sub = type("Sub", (str,), {})
    for member in (BadID("files"), Sub("files")):
        crew = Crew.from_raw([], [], False, apps=[member])
        assert not crew.ok and crew.why == "the settings could not be read"
        for kw in ({"apps": [member]}, {"held": [member]}):
            crew = Crew.from_raw(L_ASK, [], **kw)
            assert not crew.ok and "application agent ids" in crew.why and crew.is_application("main")
            assert crew_links.check_write(L_ASK, [], ["main"], **kw)[0] is None
            with pytest.raises(TypeError):
                everyone(["main"], **kw)


def test_links_max_checks_both_sets():
    for apps, held in ((["files"], bytearray()), (["files"], "web"), ((), [" web"])):
        with pytest.raises(TypeError):
            crew_links.links_max(apps, held)


def test_a_frozenset_subclass_is_read_exactly_once():
    """Codex, on 3ea8eeb: a frozenset subclass can override __iter__, so
    from_raw must snapshot it once rather than let __init__ read it again
    -- a second reading that differs would make a waiting agent ordinary."""
    class Held(frozenset):
        reads = 0

        def __iter__(self):
            type(self).reads += 1
            return super().__iter__() if type(self).reads == 1 else iter(())

    crew = Crew.from_raw([], [], held=Held(["worker"]))
    assert Held.reads == 1 and crew.held == {"worker"}
    Held.reads = 0
    crew = Crew.from_raw([link("main", "worker", ["ask"])], [], held=Held(["worker"]))
    assert crew.held == {"worker"} and not crew.allows("main", "worker", "ask")


# --- E5: the page's copy of the application agent rules, run in node against the Python -----

PAGE_IDS = ["main", "sora", "hazel", "files", "web"]
PAGE_APPS, PAGE_HELD = frozenset({"files"}), frozenset({"web"})


def _every_pair(allow, ask_first=False):
    return [link(a, b, allow, askFirst=ask_first) for a in PAGE_IDS for b in PAGE_IDS if a != b]


@needs_node
@pytest.mark.parametrize("q_raw", [[], ["hazel"], ["files"], ["sora", "files"]], ids=str)
@pytest.mark.parametrize("allow", [list(ABILITIES), ["pass"], ["message", "ask"], ["delegate"], []], ids=str)
def test_the_page_says_what_each_link_into_and_out_of_an_application_agent_carries(allow, q_raw):
    """effectiveOf is Crew.abilities with `apps` and `held`: ask and delegate
    into an approved application agent, nothing out of one, nothing into or
    out of a waiting one, quarantine as before."""
    links_raw = _every_pair(allow)
    got = page_js("""var out = {}, ids = %s;
      for (var i = 0; i < ids.length; i++) for (var j = 0; j < ids.length; j++)
        out[ids[i] + ">" + ids[j]] = effectiveOf(ids[i], ids[j]);
      return out;""" % json.dumps(PAGE_IDS), links_raw, q_raw, apps=PAGE_APPS, held=PAGE_HELD)
    crew = Crew.from_raw(links_raw, q_raw, apps=PAGE_APPS, held=PAGE_HELD)
    for a in PAGE_IDS:
        for b in PAGE_IDS:
            assert got[f"{a}>{b}"] == crew.abilities(a, b), (a, b)
    assert got["main>files"] == [x for x in ABILITIES if x in allow and x in crew_links.INTO_APP] or "files" in q_raw
    assert got["files>main"] == [] and got["main>web"] == [] and got["web>main"] == []


def test_the_page_copy_of_the_constants_is_the_daemons():
    assert page_const("linksMax") == crew_links.LINKS_MAX == crew_links.LINKS_WITH_APPS_MAX == 704
    assert tuple(page_const("intoApp")) == crew_links.INTO_APP
    assert tuple(page_const("intoQuarantine")) == crew_links.INTO_QUARANTINE


@needs_node
def test_the_page_says_the_applications_sentence_the_daemon_says():
    got = page_js('return [applicationLine("File agent"), applicationLine("")];', [], [])
    assert got == [crew_links.application_line("File agent"), crew_links.application_line("")]


@needs_node
def test_the_page_limit_is_704_with_the_daemons_words():
    at = [link(f"a{i // 64}", f"x{i % 64}") for i in range(704)]
    over = at + [link("main", "files")]
    got = page_js("""return [parseLinks(%s), parseLinks(%s), parseLinks(%s).why];""" % (
        json.dumps(at), json.dumps(over), json.dumps(over)), [], [])
    assert got[0]["links"] == parse_links(at)[0] and got[0]["why"] == ""
    assert got[1]["links"] is None and got[1]["why"] == parse_links(over)[1] == got[2]
    assert "more than 704 links" in got[2]
    assert "more than 128" not in PAGE.read_text()


@needs_node
def test_link_everyone_on_the_page_leaves_application_agents_out_as_the_daemon_does():
    cases = [
        (["main", "sora", "files", "web", "hazel"], PAGE_APPS, PAGE_HELD),
        (["main", "files", "sora"], PAGE_APPS, ()),
        (["main", "web", "sora"], (), PAGE_HELD),
        (["main", "sora", "sora", "Bad Id", "hazel"], (), ()),
        (["files", "web"], PAGE_APPS, PAGE_HELD),
        ([], PAGE_APPS, ()),
    ]
    for ids, apps, held in cases:
        got = page_js("return everyoneLinks(%s, %s, %s);" % (
            json.dumps(ids), json.dumps(sorted(apps)), json.dumps(sorted(held))), [], [])
        assert got == everyone(ids, apps=apps, held=held), (ids, apps, held)
        assert not any(e["from"] in set(apps) | set(held) or e["to"] in set(apps) | set(held) for e in got)
    # No second list given at all: as the daemon with none.
    assert page_js('return everyoneLinks(["main", "sora"]);', [], []) == everyone(["main", "sora"])


def test_the_link_everyone_button_hands_the_page_every_agent_and_the_function_leaves_them_out():
    """The button's action is linkEveryone(), whose list holds the
    application agents too, so it is everyoneLinks that leaves them out
    (and the confirmation says so)."""
    src = PAGE.read_text()
    body = _body(src, "linkEveryone")
    assert "everyoneLinks(page.ids.concat(page.appIds), page.appIds, page.heldIds)" in body
    assert "Application agents are left out" in src


@needs_node
def test_every_edit_the_page_can_make_with_application_agents_is_one_the_validator_takes():
    """As the M9 test above, with an approved and a waiting application
    agent: whatever the person clicks, trimmed as commit() trims it, is a
    pair `crew check` accepts, and no edit offers an application agent a
    link out or a pass or message in."""
    known = ["main", "sora", "hazel"]
    start_lists = [
        [],
        [link("main", "files", ["ask"]), link("main", "sora", ["ask"])],
        _every_pair(list(ABILITIES)),                       # the page sees a list full of bad links
    ]
    for links_raw in start_lists:
        got = page_js("""var ids = %s, out = [];
          var edits = [copyLinks(), everyoneLinks(ids, page.appIds, page.heldIds)];
          for (var i = 0; i < ids.length; i++) for (var j = 0; j < ids.length; j++) {
            edits.push(withLink(ids[i], ids[j])); edits.push(withReverse(ids[i], ids[j]));
            edits.push(withAskFirst(ids[i], ids[j], true)); edits.push(withoutLink(ids[i], ids[j]));
            for (var k = 0; k < page.abilities.length; k++) edits.push(withAbility(ids[i], ids[j], page.abilities[k], true));
          }
          for (var e = 0; e < edits.length; e++) out.push(trimmed(edits[e], []));
          return out;""" % json.dumps(PAGE_IDS), links_raw, [], apps=PAGE_APPS, held=PAGE_HELD)
        assert got
        for edit in got:
            # The waiting agent's saved links may be carried; new ones are not made.
            why = crew_links.check_write(edit, [], known, saved_links=links_raw,
                                         apps=PAGE_APPS, held=PAGE_HELD)[1]
            assert why == "", (links_raw, edit, why)
            for e in edit:
                assert e["from"] not in PAGE_APPS | PAGE_HELD
                if e["to"] in PAGE_APPS | PAGE_HELD:
                    assert set(e["allow"]) <= set(crew_links.INTO_APP)


@needs_node
def test_the_page_draws_no_pass_or_message_into_an_application_agent_and_no_link_out():
    start = [link("main", "files", ["ask"])]
    got = page_js("""return { on: withAbility("main", "files", "pass", true), msg: withAbility("main", "files", "message", true),
                               delegate: withAbility("main", "files", "delegate", true),
                               out: withLink("files", "main"), intoWaiting: withLink("main", "web"),
                               reverse: withReverse("main", "files") };""", start, [], apps=PAGE_APPS, held=PAGE_HELD)
    norm = parse_links(start)[0]
    assert got["on"] == norm and got["msg"] == norm and got["out"] == norm
    assert got["intoWaiting"] == norm and got["reverse"] == norm
    assert got["delegate"][0]["allow"] == ["ask", "delegate"]
    # Not drawn either: the chips refuse the two with the daemon's sentence.
    src = PAGE.read_text()
    assert "ed.pg.applicationLine(ed.pg.labelOf(ed.to))" in src


# --- E5: what the Crew map may write, by size ---------------------------------------------

def test_the_page_sizes_are_the_daemons_and_a_little_under():
    import collab
    import runtime
    assert page_const("checkMax") == collab.CREW_CHECK_MAX
    assert page_const("writeMax") < runtime.BAR_SET_MAX
    assert runtime.BAR_SET_MAX - page_const("writeMax") >= 4096


@needs_node
@pytest.mark.parametrize("text", ["", "abc", "café", "€ uro", "\U0001f600 face", "  sep", 'q"\\\n\t\x01 ctl'])
def test_the_pages_byte_count_is_the_daemons(text):
    from test_agents_page import function_source, run_js
    script = function_source(PAGE, "byteLength") + "\nprocess.stdout.write(JSON.stringify([byteLength(%s), byteLength(JSON.stringify(%s))]));" % (
        json.dumps(text), json.dumps([text]))
    got = run_js(script)
    assert got[0] == len(text.encode())
    assert got[1] == len(json.dumps([text], ensure_ascii=False, separators=(",", ":")).encode())


@needs_node
def test_a_list_too_long_to_check_or_to_write_is_not_saved_and_says_so():
    """704 links of 48-character ids allowing everything is 123,905 bytes:
    over what `omarchy bar set` takes (120 KiB), so the limit alone does not
    keep a list writable. The check's own limit (256 KiB, the saved list sent
    too) is not reached first any more; the page says which, and queues nothing."""
    import runtime
    long_id = lambda i: ("a%d" % i).ljust(48, "x")
    worst = [link(long_id(i), long_id(1000 + i), list(ABILITIES), askFirst=True) for i in range(704)]
    assert len(json.dumps(worst, ensure_ascii=False, separators=(",", ":")).encode()) > runtime.BAR_SET_MAX
    got = queue_js("""var links = %s;
      commit(links, [], "worst");
      return { queue: page.queue.length, note: page.saveNote, runs: runs.length,
               big: tooLong(links, []), small: tooLong(links.slice(0, 3), []) };""" % json.dumps(worst), {})
    assert got["queue"] == 0 and got["runs"] == 0 and got["small"] == ""
    assert got["note"].startswith("Not saved: ") and "more than can be saved" in got["big"]
    # With the check's limit low enough, it is the check that stops it.
    got = queue_js("""var links = %s;
      page.checkMax = 1000;
      return { big: tooLong(links, []) };""" % json.dumps(worst), {})
    assert "too many to check" in got["big"]
    # The biggest list the validator can take, 9 voice agents and 64
    # application agents, is under the page's write cap.
    ids = [long_id(i) for i in range(9)]
    apps = [long_id(100 + i) for i in range(64)]
    full = [link(a, b, list(ABILITIES), askFirst=True) for a in ids for b in ids if a != b] + \
           [link(a, b, list(crew_links.INTO_APP), askFirst=True) for a in ids for b in apps]
    assert len(full) == 648 and crew_links.check_write(full, [], ids, apps=apps)[1] == ""
    assert len(json.dumps(full, ensure_ascii=False, separators=(",", ":")).encode()) <= page_const("writeMax")


@needs_node
def test_the_check_refuses_what_the_page_would_refuse_at_the_same_size():
    import collab
    import io
    cap = collab.CREW_CHECK_MAX
    for extra, ok in ((0, True), (1, False)):
        pad = " " * (cap - len('{"crewLinks": [], "crewQuarantine": []}\n') + extra)
        line = '{"crewLinks": [], "crewQuarantine": []}' + pad + "\n"
        out = io.StringIO()
        collab.cli_crew(["check"], io.StringIO(line), out, io.StringIO(), cfg=_Cfg())
        assert ("too long" not in out.getvalue()) is ok, extra


@needs_node
def test_the_check_body_carries_the_saved_lists_as_well_so_the_pages_size_counts_them_twice():
    """`crew check` is sent the lists to judge and the lists as saved (it
    compares them), so the bytes it reads are spent on both. checkBody() is
    what the page measures and sends; leave the saved lists out and the page
    would let through what the check then refuses."""
    saved = [link("a%d" % i, "b%d" % i, ["ask"]) for i in range(100)]
    new = saved + [link("a1", "c", ["ask"])]
    got = queue_js("""var body = checkBody(%s, []);
      return { body: body, len: body.length };""" % json.dumps(new), {"crewLinks": saved, "crewQuarantine": []})
    sent = json.loads(got["body"])
    assert set(sent) == {"crewLinks", "crewQuarantine", "saved"}
    assert sent["saved"] == {"crewLinks": saved, "crewQuarantine": []} and sent["crewLinks"] == new
    assert got["body"].endswith("\n") and got["len"] > 2 * len(json.dumps(saved, separators=(",", ":")))


@needs_node
def test_a_save_at_the_largest_list_the_page_allows_is_accepted_by_the_check():
    """Both caps at once (704 links and 112 KiB), with the same list already
    saved so the check is sent it twice: the page queues it, and `crew check`
    reads the whole line (it used to refuse anything past 64 KiB)."""
    import collab
    import io
    long_id = lambda i: ("a%d" % i).ljust(40, "x")
    links = [link(long_id(i), long_id(1000 + i), list(ABILITIES), askFirst=True) for i in range(704)]
    while len(json.dumps(links, ensure_ascii=False, separators=(",", ":")).encode()) > page_const("writeMax"):
        links.pop()
    size = len(json.dumps(links, ensure_ascii=False, separators=(",", ":")).encode())
    assert size > 100 * 1024, size
    got = queue_js("""var links = %s;
      return { why: tooLong(links, ["q1", "q2"]), body: checkBody(links, ["q1", "q2"]) };""" % json.dumps(links),
                   {"crewLinks": links, "crewQuarantine": ["q1", "q2"]})
    assert got["why"] == "", got["why"]
    assert len(got["body"]) > 2 * size and len(got["body"]) <= collab.CREW_CHECK_MAX
    out = io.StringIO()
    collab.cli_crew(["check"], io.StringIO(got["body"]), out, io.StringIO(), cfg=_Cfg())
    assert "too long" not in out.getvalue()


@needs_node
def test_a_saved_link_into_a_waiting_agent_can_only_be_narrowed_as_the_validator_says():
    """crew_links carries a saved link to a waiting application agent but
    refuses a new ability or a cleared Ask-me-first on it. The page makes
    neither edit; narrowing is still offered."""
    held = sorted(PAGE_HELD)[0]
    saved = [link("main", held, ["ask"], askFirst=True)]
    known = ["main", "sora", "hazel"]
    # What Python says about each edit.
    widened = [link("main", held, ["ask", "delegate"], askFirst=True)]
    cleared = [link("main", held, ["ask"], askFirst=False)]
    narrowed = [link("main", held, [], askFirst=True)]
    for edit, ok in ((widened, False), (cleared, False), (narrowed, True)):
        why = crew_links.check_write(edit, [], known, saved_links=saved, apps=PAGE_APPS, held=PAGE_HELD)[1]
        assert (why == "") is ok, (edit, why)
    got = page_js("""return { add: withAbility("main", "%s", "delegate", true),
                              clear: withAskFirst("main", "%s", false),
                              same: copyLinks(),
                              narrow: withAbility("main", "%s", "ask", false),
                              askOn: withAskFirst("main", "%s", true) };""" % ((held,) * 4),
                  saved, [], apps=PAGE_APPS, held=PAGE_HELD)
    assert got["add"] == got["same"] and got["clear"] == got["same"] and got["askOn"] == got["same"]
    assert got["narrow"][0]["allow"] == []


# --- the Crew map's drawing (node EM) -----------------------------------------------
#
# What is drawn is worked out in one pure function, drawPlan, from the saved
# links, the quarantine and the teams, so the drawing can be tested to never say
# more than the saved links. These run it in node and hold it to the daemon's
# own Crew (abilities per pair), over hand-made cases and over a few hundred
# random ones.

PLAN_FUNCTIONS = ["validId", "isAppLike", "isQuarantined", "linkOf", "copyLinks", "allowOn", "sigOf", "teamEnd",
                  "isTeamEnd", "agreedSig", "outlineSig", "drawPlan", "teamIn", "teamNamed", "focusOn",
                  "validTeamName", "parseTeams", "teamHolding", "freshTeamName", "teamsKept", "teamsTogether",
                  "teamsWithout", "teamsRenamed", "teamsDisbanded", "withTeamLink", "withLinkIntoTeam",
                  "abilityTweaked", "askFirstTweaked", "withLineAbility", "withLineAskFirst", "withoutLinks",
                  "offerFor", "withLinksAdded", "offerNow", "lineCover", "coverWords", "idleWhy", "lineSentence", "teamSentence",
                  "lineRemoval", "removalQuestion", "trimLosses", "lossWords", "trimmed"]


_FN_CACHE: dict = {}


def _plan_fns(src: str | None) -> str:
    """The drawing functions' source, read once per page text (reading the page
    for each of thirty functions on every call took a second a call)."""
    from test_agents_page import function_source
    key = None if src is None else hash(src)
    if key not in _FN_CACHE:
        _FN_CACHE[key] = "\n".join(function_source(PAGE, n, src) for n in PLAN_FUNCTIONS)
    return _FN_CACHE[key]


def em_js(calls: str, links_raw=(), q_raw=(), teams=(), apps=(), held=(), ids=("main", "sora", "hazel", "nova"),
          src: str | None = None, stubs: str = ""):
    """Run `calls` with the page's drawing functions (from `src` when a mutated
    copy of the page is given: the same length, so the positions still hold)."""
    from test_agents_page import run_js
    fns = _plan_fns(src)
    script = f"""
var page = {{ abilities: ["ask", "delegate", "message", "pass"], intoQuarantine: ["ask", "delegate"],
              intoApp: {json.dumps(page_const("intoApp"))}, teamsMax: {json.dumps(page_const("teamsMax"))},
              appIds: {json.dumps(sorted(apps))}, heldIds: {json.dumps(sorted(held))} }};
{fns}
function labelOf(id) {{ return id.charAt(0).toUpperCase() + id.slice(1) }}
function endLabel(e) {{ return e.indexOf("team:") === 0 ? e.slice(5) : labelOf(e) }}
{stubs}
var IDS = {json.dumps(list(ids))};
page.links = {json.dumps(list(links_raw))}; page.quarantine = {json.dumps(list(q_raw))};
page.savedLinks = page.links; page.savedQuarantine = page.quarantine;
var TEAMS = {json.dumps(list(teams))};
function plan() {{ return drawPlan(page.links, page.quarantine, TEAMS, page.appIds, page.heldIds, IDS); }}
process.stdout.write(JSON.stringify((function() {{ {calls} }})()));
"""
    return run_js(script)


def _mutated(old: str, new: str) -> str:
    text = PAGE.read_text()
    assert len(old) == len(new) and text.count(old) >= 1, old
    return text.replace(old, new)


def _same(frm, to, allow=("ask",), ask_first=False):
    return link(frm, to, allow, askFirst=ask_first)


TEAM = [{"name": "Core", "members": ["main", "sora", "hazel"]}]


def _inside(members, allow=("ask", "delegate"), ask_first=False):
    return [_same(a, b, allow, ask_first) for a in members for b in members if a != b]


def _lines(plan):
    return {(L["from"], L["to"]): L for L in plan["lines"]}


def _team_line_checks(src=None):
    """The three truths about a team line, as assertions over drawPlan. Called
    again on a mutated page to see them fail (test_the_every_member_check_is_caught)."""
    members = TEAM[0]["members"]
    all_x = [_same(m, "nova", ("ask",)) for m in members]
    # Every member has it: one line from the outline, none of the members' own.
    p = em_js("return plan();", all_x, [], TEAM, src=src)
    assert [(L["from"], L["to"]) for L in p["lines"]] == [("team:Core", "nova")]
    assert sorted((l["from"], l["to"]) for l in p["lines"][0]["links"]) == sorted((m, "nova") for m in members)
    # One member lacks it: no team line, ever; the others' own lines are drawn.
    for lacking in members:
        some = [l for l in all_x if l["from"] != lacking]
        p = em_js("return plan();", some, [], TEAM, src=src)
        keys = sorted(L["key"] for L in p["lines"])
        assert keys == sorted(f"{m}>nova" for m in members if m != lacking), (lacking, keys)
        assert not any(L["from"].startswith("team:") for L in p["lines"]), lacking
    # One member's link carries something else, asks first, or carries nothing
    # now: the same, no team line.
    for odd in (_same("hazel", "nova", ("ask", "delegate")), _same("hazel", "nova", ("ask",), True),
                _same("hazel", "nova", ())):
        rest = [l for l in all_x if l["from"] != "hazel"] + [odd]
        p = em_js("return plan();", rest, [], TEAM, src=src)
        assert not any(L["from"].startswith("team:") for L in p["lines"]), odd
        assert sorted(L["key"] for L in p["lines"]) == ["hazel>nova", "main>nova", "sora>nova"]


@needs_node
def test_a_team_line_is_never_drawn_when_one_member_lacks_the_link():
    _team_line_checks()


@needs_node
def test_links_that_carry_nothing_are_one_dashed_team_line_when_every_member_has_it():
    members = TEAM[0]["members"]
    why = "nothing, Files may be asked only by you"
    stub = ("function effectiveLineOn(a, b) { return labelOf(a) + ' → ' + labelOf(b) + ': %s' }" % why)
    for to, more in (("files", {"apps": ["files"], "held": ["files"]}), ("nova", {"held": ["nova"]}), ("files", {"apps": ["files"]})):
        allow = ("ask", "delegate") if more.get("held") else ()
        every = [_same(m, to, allow) for m in members]
        p, said = em_js("var p = plan(); return [p, lineSentence(p.lines[0])];", every, [], TEAM, stubs=stub, **more)
        assert [L["key"] for L in p["lines"]] == ["team:Core>" + to]
        L = p["lines"][0]
        assert L["inert"] is True and L["allow"] == [] and L["saved"] == list(allow) and L["two"] is False
        assert sorted(l["from"] for l in L["links"]) == sorted(members)
        assert "3 links" in said and why in said
        # A member without it, or whose link is saved otherwise: each its own line.
        for rest in ([], [_same("hazel", to, ("message",))], [_same("hazel", to, allow, True)]):
            some = [l for l in every if l["from"] != "hazel"] + rest
            p = em_js("return plan();", some, [], TEAM, **more)
            assert sorted(L["key"] for L in p["lines"]) == sorted(f"{l['from']}>{to}" for l in some), (to, rest)
    # An agent's links into the team, the same.
    p = em_js("return plan();", [_same("nova", m, ("ask",)) for m in members], ["nova"], TEAM)
    assert [(L["key"], L["inert"]) for L in p["lines"]] == [("nova>team:Core", True)]


TWO_TEAMS = [{"name": "Core", "members": ["main", "sora"]}, {"name": "Side", "members": ["hazel", "nova"]}]


@needs_node
def test_two_teams_are_one_line_only_while_every_member_is_linked_to_every_member():
    core, side = (t["members"] for t in TWO_TEAMS)
    there = [_same(a, b, ("ask", "delegate")) for a in core for b in side]
    back = [_same(b, a, ("ask", "delegate")) for a in core for b in side]
    p, said = em_js("var p = plan(); return [p, lineSentence(p.lines[0])];", there, [], TWO_TEAMS)
    assert [(L["key"], L["two"], len(L["links"])) for L in p["lines"]] == [("team:Core>team:Side", False, 4)]
    assert said == "Core → Side: ask, delegate · 4 links from the agents in Core to the agents in Side, one for each pair"
    p, said = em_js("var p = plan(); return [p, lineSentence(p.lines[0])];", there + back, [], TWO_TEAMS)
    assert [(L["key"], L["two"], len(L["links"])) for L in p["lines"]] == [("team:Core>team:Side", True, 8)]
    assert "4 links from the agents in Side to the agents in Core" in said
    # Any one pair missing or different: no line between the outlines, and nothing lost.
    for n in range(len(there)):
        for odd in ([], [dict(there[n], allow=["ask"])], [dict(there[n], askFirst=True)]):
            some = there[:n] + there[n + 1:] + odd
            p = em_js("return plan();", some, [], TWO_TEAMS)
            assert not any(L["from"].startswith("team:") and L["to"].startswith("team:") for L in p["lines"]), (n, odd)
            assert sum(len(L["links"]) for L in p["lines"]) == len(some)
    # An agent joining Core is still offered a link to each agent in Side.
    got = em_js("return offerFor(plan(), page.links, 'Core', 'atlas', [], [], []);", there, [], TWO_TEAMS,
                ids=("main", "sora", "hazel", "nova", "atlas"))
    assert got == [{"from": "atlas", "to": b, "allow": ["ask", "delegate"], "askFirst": False} for b in side]


@needs_node
def test_removing_one_members_link_turns_the_team_line_into_the_others_own_lines():
    members = TEAM[0]["members"]
    every = [_same(m, "nova", ("ask", "delegate"), True) for m in members]
    before = em_js("return plan();", every, [], TEAM)
    assert [L["key"] for L in before["lines"]] == ["team:Core>nova"]
    assert before["lines"][0]["allow"] == ["ask", "delegate"] and before["lines"][0]["askFirst"] is True
    after = em_js("return plan();", every, [], TEAM) if False else em_js(
        "page.links = withoutLinks([{from: 'hazel', to: 'nova'}]); return plan();", every, [], TEAM)
    assert sorted(L["key"] for L in after["lines"]) == ["main>nova", "sora>nova"]
    for L in after["lines"]:
        assert L["allow"] == ["ask", "delegate"] and L["askFirst"] is True and len(L["links"]) == 1
    # And back: put the link back and the team line is again one line.
    again = em_js("page.links = withoutLinks([{from: 'hazel', to: 'nova'}]); page.links.push(%s); return plan();"
                  % json.dumps(every[2]), every, [], TEAM)
    assert [L["key"] for L in again["lines"]] == ["team:Core>nova"]


@needs_node
def test_the_saved_list_after_linking_an_outline_is_one_link_per_member():
    members = TEAM[0]["members"]
    got = em_js("return [withTeamLink(%s, 'nova'), withLinkIntoTeam('nova', %s)];" % (
        json.dumps(members), json.dumps(members)), [], [], TEAM)
    out_of, into = got
    assert sorted((l["from"], l["to"]) for l in out_of) == sorted((m, "nova") for m in members)
    assert all(l["allow"] == ["ask"] and l["askFirst"] is False for l in out_of)
    assert sorted((l["from"], l["to"]) for l in into) == sorted(("nova", m) for m in members)
    # The daemon reads each as a link the member may use, and nothing more.
    crew = Crew.from_raw(out_of, [])
    assert crew.ok and all(crew.abilities(m, "nova") == ["ask"] for m in members) and crew.abilities("nova", "main") == []
    # One already there is kept as it is and not written again; a member that
    # starts nothing (quarantined) is left out; a member is never linked to itself.
    have = [_same("sora", "nova", ("ask", "delegate"), True)]
    more = em_js("return [withTeamLink(%s, 'nova'), withTeamLink(%s, 'sora')];" % (
        json.dumps(members), json.dumps(members)), have, ["hazel"], TEAM)
    assert more[0] == parse_links(have)[0] + [{"from": "main", "to": "nova", "allow": ["ask"], "askFirst": False}]
    assert sorted((l["from"], l["to"]) for l in more[1][1:]) == [("main", "sora")]
    # Into an application agent: ask, as a line drawn onto it, never more.
    into_app = em_js("return withTeamLink(%s, 'files');" % json.dumps(members), [], [], TEAM, apps=["files"])
    assert len(into_app) == 3 and all(l["allow"] == ["ask"] for l in into_app)
    # None into a waiting one.
    assert em_js("return withTeamLink(%s, 'web');" % json.dumps(members), [], [], TEAM, held=["web"]) == []


@needs_node
def test_linking_an_outline_goes_through_commit_and_the_check_like_any_edit():
    """linkTeam hands one whole list to commit(), which is the only way a list
    is saved; what the check takes is saved as is."""
    from test_agents_page import function_source
    members = TEAM[0]["members"]
    names = QUEUE_FUNCTIONS + ["teamNamed", "withTeamLink", "validId", "isQuarantined", "linkOf", "copyLinks", "linkTeam",
                               "labelOf", "isAppLike"]
    names = list(dict.fromkeys(names))
    fns = "\n".join(function_source(PAGE, n) for n in names)
    canon = function_source(ROOT / "Settings.qml", "crewCanon")
    script = f"""
{canon}
var writes = [], runs = [];
var page = {{ intoQuarantine: ["ask", "delegate"], queue: [], saveNote: "", expectSaved: "", readable: true,
              intoApp: {json.dumps(page_const("intoApp"))}, writeMax: {page_const("writeMax")},
              checkMax: {page_const("checkMax")}, appIds: [], heldIds: [], links: [], quarantine: [],
              pendingQuarantine: "", lastAction: "",
              plan: {{ teams: [{{ name: "Core", members: {json.dumps(members)}, whole: true }}], lines: [] }},
              s: {{ cfg: {{ crewLinks: [], crewQuarantine: [] }}, crewCanon: crewCanon, crewOwnWrite: function() {{}},
                    store: {{ pending: {{}} }}, mainLabel: "Theo", voiceAgents: [],
                    agentId: function(e) {{ return e.id }}, agentLabel: function(e) {{ return e.id }},
                    put: function(k, v) {{ writes.push([k, v]); page.s.cfg[k] = v }} }} }};
var checker = {{ running: false, head: null, launched: false, pending: "", out: "", gotOut: false, gotExit: false, code: -1 }};
Object.defineProperty(checker, "running", {{ get: function() {{ return this._r || false }},
  set: function(v) {{ this._r = v; if (v) runs.push(JSON.parse(this.pending)) }} }});
{fns}
function appRowOf() {{ return null }}
function entryOf() {{ return null }}
page.trimmed = trimmed; page.nextCheck = nextCheck; page.refused = refused; page.crewSettling = crewSettling;
page.labelOf = labelOf;
linkTeam("Core", "nova");
var asked = runs.length ? runs[runs.length - 1] : null;
var before = writes.length;
var h = checker.head; checker.running = false; checker.head = null;
checked(h, JSON.stringify({{ ok: true, crewLinks: asked.crewLinks, crewQuarantine: asked.crewQuarantine }}), 0);
process.stdout.write(JSON.stringify({{ asked: asked, writes: writes, before: before }}));
"""
    from test_agents_page import run_js
    got = run_js(script)
    assert [(l["from"], l["to"]) for l in got["asked"]["crewLinks"]] == [(m, "nova") for m in members]
    assert got["before"] == 0, "nothing is saved until the check has said yes"
    assert [w[0] for w in got["writes"]] == ["crewLinks"] and len(got["writes"][0][1]) == 3


def _random_cases(n=300, seed=20261219):
    import random
    rnd = random.Random(seed)
    voice = ["main", "sora", "hazel", "nova", "atlas", "max"]
    apps, held = ["files", "web"], ["memo"]
    cases = []
    for _ in range(n):
        links, seen = [], set()
        pool = voice + apps + held

        def add(a, b, allow, ask):
            if a != b and (a, b) not in seen:
                seen.add((a, b))
                links.append(link(a, b, allow, askFirst=ask))
        teams, free = [], voice[:]
        rnd.shuffle(free)
        for t in range(rnd.choice([0, 1, 1, 2, 2])):
            size = rnd.choice([2, 3, 3, 4])
            if len(free) < size:
                break
            mem = [free.pop() for _ in range(size)]
            teams.append({"name": f"T{t}", "members": mem})
            sig = (rnd.sample(list(ABILITIES), rnd.randint(1, 4)), rnd.random() < 0.3)
            for a in mem:
                for b in mem:
                    if a != b and rnd.random() < 0.9:
                        add(a, b, sig[0] if rnd.random() < 0.9 else ["ask"], sig[1])
            for x in pool:
                if x in mem:
                    continue
                if rnd.random() < 0.5:
                    s2 = (rnd.sample(list(ABILITIES), rnd.randint(0, 4)), rnd.random() < 0.3)
                    for a in mem:
                        if rnd.random() < 0.93:
                            add(a, x, s2[0], s2[1])
                if x in voice and rnd.random() < 0.3:
                    s3 = (rnd.sample(list(ABILITIES), rnd.randint(1, 4)), rnd.random() < 0.3)
                    for a in mem:
                        if rnd.random() < 0.93:
                            add(x, a, s3[0], s3[1])
        # Two teams, every member to every member (now and then one short).
        if len(teams) > 1 and rnd.random() < 0.9:
            one, two = rnd.sample(teams, 2)
            s4 = (rnd.sample(list(ABILITIES), rnd.randint(1, 4)), rnd.random() < 0.3)
            across = {(a, b) for a in one["members"] for b in two["members"]}
            links[:] = [l for l in links if (l["from"], l["to"]) not in across]
            seen -= across
            for a in one["members"]:
                for b in two["members"]:
                    if rnd.random() < 0.97:
                        add(a, b, s4[0], s4[1])
        for _ in range(rnd.randint(0, 14)):
            a, b = rnd.choice(pool), rnd.choice(pool)
            add(a, b, rnd.sample(list(ABILITIES), rnd.randint(0, 4)), rnd.random() < 0.3)
        # Two-way pairs that agree, so merging happens.
        for _ in range(rnd.randint(0, 4)):
            a, b = rnd.sample(voice, 2)
            al = rnd.sample(list(ABILITIES), rnd.randint(1, 4))
            add(a, b, al, False)
            add(b, a, al, False)
        q = rnd.sample(voice + apps, rnd.choice([0, 0, 1, 2]))
        if rnd.random() < 0.15:
            teams.append({"name": "Mixed", "members": ["files", "ghost", voice[0], voice[0]]})
        cases.append({"links": links, "q": q, "teams": teams})
    return cases, voice, apps, held


@needs_node
def test_the_drawing_never_says_more_than_the_saved_links_whatever_the_lists():
    """Over random lists, teams and quarantine: every line says what the daemon's
    Crew says of each link it stands for, every drawable saved link is in exactly
    one line or inside an outline that is true of every pair, a team line stands
    for exactly one link per member, and no line stands for a link nobody saved."""
    cases, voice, apps, held = _random_cases()
    from test_agents_page import run_js
    fns = _plan_fns(None)
    script = f"""
var page = {{ abilities: ["ask", "delegate", "message", "pass"], intoQuarantine: ["ask", "delegate"],
              intoApp: {json.dumps(page_const("intoApp"))}, appIds: {json.dumps(apps)}, heldIds: {json.dumps(held)} }};
{fns}
var CASES = {json.dumps(cases)}, IDS = {json.dumps(voice)};
process.stdout.write(JSON.stringify(CASES.map(function(c) {{
  return drawPlan(parseLinksOnly(c.links), c.q, c.teams, page.appIds, page.heldIds, IDS); }})));
function parseLinksOnly(l) {{ return l.map(function(x) {{ return {{ from: x.from, to: x.to, allow: page.abilities.filter(function(a) {{ return x.allow.indexOf(a) >= 0 }}), askFirst: x.askFirst === true }} }}) }}
"""
    plans = run_js(script)
    outlines = lines_seen = team_lines = twos = team_to_team = dashed_teams = 0
    for case, plan in zip(cases, plans):
        links_raw = case["links"]
        crew = Crew.from_raw(links_raw, case["q"], apps=frozenset(apps), held=frozenset(held))
        saved = {(l["from"], l["to"]): l for l in links_raw}
        drawable = {k: v for k, v in saved.items() if k[0] in voice and (k[1] in voice or k[1] in apps)}
        covered = {}
        teams = {t["name"]: t for t in plan["teams"]}
        raw_teams = {t["name"]: t for t in case["teams"]}
        for t in plan["teams"]:
            assert len(t["members"]) >= 2 and not set(t["members"]) & set(case["q"])
            assert set(t["members"]) <= set(voice)
            assert t["whole"] == (set(raw_teams[t["name"]]["members"]) == set(t["members"])), ("whole means every saved member is drawn", t)
        owners = [m for t in plan["teams"] for m in t["members"]]
        assert len(owners) == len(set(owners)), "an agent is in one team"
        keys = [L["key"] for L in plan["lines"]]
        assert len(keys) == len(set(keys))
        for L in plan["lines"]:
            lines_seen += 1
            for pair in L["links"]:
                k = (pair["from"], pair["to"])
                assert k in drawable, ("a line stands for a link nobody saved", k)
                covered[k] = covered.get(k, 0) + 1
                got = crew.abilities(*k)
                assert got == L["allow"], ("says more or less than the daemon", k, L)
                if not L["inert"]:
                    assert L["askFirst"] == (saved[k].get("askFirst") is True), (k, L)
            if L["inert"]:
                assert L["allow"] == [] and not L["two"]
            ends = [L["from"], L["to"]]
            members = [teams[e[5:]]["members"] for e in ends if e.startswith("team:")]
            if members:
                team_lines += 1
                def at(e):
                    return teams[e[5:]]["members"] if e.startswith("team:") else [e]
                assert all(teams[e[5:]]["whole"] for e in ends if e.startswith("team:")), "a team that is only a group has no team line"
                team_to_team += len(members) == 2
                want = {(a, b) for a in at(ends[0]) for b in at(ends[1])}
                if L["two"]:
                    want |= {(b, a) for a, b in want}
                assert {(p["from"], p["to"]) for p in L["links"]} == want, ("one link per member", L)
                if L["inert"]:
                    alike = {(frozenset(saved[k]["allow"]), saved[k].get("askFirst") is True) for k in want}
                    assert alike == {(frozenset(L["saved"]), L["askFirst"])}, ("saved the same", L)
                    dashed_teams += 1
                else:
                    assert L["allow"] and L["saved"] == L["allow"]
            else:
                want = {(L["from"], L["to"])} | ({(L["to"], L["from"])} if L["two"] else set())
                assert {(p["from"], p["to"]) for p in L["links"]} == want, L
            if L["two"]:
                twos += 1
                assert L["allow"], L
            # No line has its opposite drawn separately unless the two differ.
            rev = [M for M in plan["lines"] if (M["from"], M["to"]) == (L["to"], L["from"])]
            assert L["opposite"] == bool(rev) and (not L["two"] or not rev), L
            if L["opposite"]:
                assert not (L["sig"] == rev[0]["sig"] and not L["inert"] and not rev[0]["inert"]), "equal two ways is one line"
        for t in plan["teams"]:
            pairs = [(a, b) for a in t["members"] for b in t["members"] if a != b]
            alike = {(tuple(crew.abilities(a, b)), saved.get((a, b), {}).get("askFirst") is True) for a, b in pairs}
            every = all((a, b) in saved and crew.abilities(a, b) for a, b in pairs) and len(alike) == 1
            assert t["complete"] == (every and t["whole"]), ("an outline is complete only while every pair is, and every member is drawn", t)
            if t["complete"]:
                outlines += 1
                assert t["allow"] and list(alike)[0] == (tuple(t["allow"]), t["askFirst"])
                for pair in pairs:
                    assert pair not in covered, "a complete outline replaces the lines between its members"
                    covered[pair] = 1
            else:
                assert t["allow"] == [] and t["askFirst"] is False
        # Nothing drawable is left out.
        assert set(covered) == set(drawable), (set(drawable) - set(covered), case)
        assert all(v == 1 for v in covered.values())
        assert plan["linkCount"] == len(drawable)
    # The random cases do exercise every shape (a vacuous pass is no pass).
    assert outlines > 20 and team_lines > 40 and twos > 40 and lines_seen > 1000, (outlines, team_lines, twos, lines_seen)
    assert team_to_team > 10 and dashed_teams > 10, (team_to_team, dashed_teams)


@needs_node
def test_the_every_member_check_is_caught_when_it_is_weakened():
    """Mutations of the two "every" checks (a team line needs every member; an
    outline needs every pair): the tests above fail on each."""
    _team_line_checks()
    weak_line = _mutated("var all = members.every(function(m) {\n      var d = dmap[out", "var all = members.some (function(m) {\n      var d = dmap[out")
    with pytest.raises(AssertionError):
        _team_line_checks(weak_line)
    weak_pairs = _mutated("var all = members.every(function(a) {\n      return members.every(function(b) {",
                          "var all = members.some (function(a) {\n      return members.every(function(b) {")
    with pytest.raises(AssertionError):
        _outline_checks(weak_pairs)
    weak_inner = _mutated("var all = members.every(function(a) {\n      return members.every(function(b) {",
                          "var all = members.every(function(a) {\n      return members.some (function(b) {")
    with pytest.raises(AssertionError):
        _outline_checks(weak_inner)
    _outline_checks()


def _outline_checks(src=None):
    members = TEAM[0]["members"]
    full = _inside(members)
    p = em_js("return plan();", full, [], TEAM, src=src)
    assert p["teams"][0]["complete"] is True and p["lines"] == []
    assert p["teams"][0]["allow"] == ["ask", "delegate"] and p["teams"][0]["askFirst"] is False
    # One pair linked only one way: the outline is only a group, every link inside is drawn.
    for drop in range(len(full)):
        some = full[:drop] + full[drop + 1:]
        p = em_js("return plan();", some, [], TEAM, src=src)
        assert p["teams"][0]["complete"] is False, drop
        assert sorted(L["key"] for L in p["lines"] if not L["two"]) or any(L["two"] for L in p["lines"]), drop
        assert sum(len(L["links"]) for L in p["lines"]) == len(some)
    # One pair carrying something else, or asking first: not complete.
    for odd in (_same("main", "sora", ("ask",)), _same("main", "sora", ("ask", "delegate"), True)):
        some = [l for l in full if (l["from"], l["to"]) != ("main", "sora")] + [odd]
        p = em_js("return plan();", some, [], TEAM, src=src)
        assert p["teams"][0]["complete"] is False
    # Every pair linked both ways but carrying nothing: nothing to say, so no outline claim.
    empty = _inside(members, ())
    assert em_js("return plan();", empty, [], TEAM, src=src)["teams"][0]["complete"] is False


@needs_node
def test_an_outline_is_complete_only_while_every_pair_is_linked_both_ways_the_same():
    _outline_checks()


@needs_node
def test_two_ways_that_carry_the_same_are_one_line_and_otherwise_two():
    same = [_same("main", "sora", ("ask", "delegate"), True), _same("sora", "main", ("ask", "delegate"), True)]
    p = em_js("return plan();", same, [], [])
    assert len(p["lines"]) == 1 and p["lines"][0]["two"] is True and len(p["lines"][0]["links"]) == 2
    for other in (_same("sora", "main", ("ask",)), _same("sora", "main", ("ask", "delegate"), False)):
        p = em_js("return plan();", [same[0], other], [], [])
        assert sorted(L["key"] for L in p["lines"]) == ["main>sora", "sora>main"]
        assert all(L["two"] is False and L["opposite"] is True for L in p["lines"])
    # Two links that carry nothing are two dashed lines, not one.
    p = em_js("return plan();", [_same("main", "sora", ()), _same("sora", "main", ())], [], [])
    assert len(p["lines"]) == 2 and all(L["inert"] for L in p["lines"])
    # What differs only in what quarantine removes is the same: both carry ask and delegate...
    q = em_js("return plan();", [_same("main", "sora", ("ask", "delegate", "pass")), _same("sora", "main", ("ask", "delegate"))],
              ["hazel"], [])
    assert len(q["lines"]) == 2          # sora is not quarantined: pass still differs
    q = em_js("return plan();", [_same("main", "hazel", ("ask", "delegate", "pass")), _same("hazel", "main", ("ask",))],
              ["hazel"], [])
    assert [L["key"] for L in q["lines"]] == ["main>hazel", "hazel>main"] and q["lines"][0]["allow"] == ["ask", "delegate"]
    assert q["lines"][1]["inert"] is True, "nothing leaves a quarantined agent"


@needs_node
def test_a_team_line_can_be_two_way_and_goes_to_application_agents():
    members = TEAM[0]["members"]
    both = [_same(m, "nova", ("ask", "delegate")) for m in members] + [_same("nova", m, ("ask", "delegate")) for m in members]
    p = em_js("return plan();", both, [], TEAM)
    assert [(L["key"], L["two"]) for L in p["lines"]] == [("team:Core>nova", True)] and len(p["lines"][0]["links"]) == 6
    into_app = [_same(m, "files", ("ask", "delegate", "pass")) for m in members]
    p = em_js("return plan();", into_app, [], TEAM, apps=["files"])
    assert [(L["key"], L["allow"]) for L in p["lines"]] == [("team:Core>files", ["ask", "delegate"])]
    # A link into a waiting agent, or from a stranger to the page, is not drawn.
    p = em_js("return plan();", [_same("main", "memo"), _same("main", "ghost")], [], [], held=["memo"])
    assert p["lines"] == [] and p["linkCount"] == 0


@needs_node
def test_a_team_needs_two_drawn_members_and_an_agent_is_in_one_team():
    teams = [{"name": "A", "members": ["main", "sora"]}, {"name": "B", "members": ["sora", "hazel", "nova"]},
             {"name": "A", "members": ["hazel", "nova"]}, {"name": "C", "members": ["files", "ghost", "main"]},
             {"name": "D", "members": ["nova"]}]
    p = em_js("return plan();", [], ["nova"], teams, apps=["files"])
    assert [(t["name"], t["members"]) for t in p["teams"]] == [("A", ["main", "sora"]), ("B", ["hazel"])] or \
        [(t["name"], t["members"]) for t in p["teams"]] == [("A", ["main", "sora"])]
    # Nothing that is not a name and a list is a team.
    assert em_js("return plan();", [], [], [None, 3, {"name": 1, "members": []}, {"name": "x"}])["teams"] == []


@needs_node
def test_selecting_an_agent_keeps_bright_what_applies_to_it_team_lines_included():
    members = TEAM[0]["members"] + []
    links = _inside(members) + [_same(m, "files", ("ask",)) for m in members] + [_same("nova", "main", ("ask",)),
                                                                                  _same("nova", "files", ("ask",))]
    got = em_js("""var p = plan();
      return { p: p, member: focusOn(p, { kind: "agent", id: "hazel" }), outsider: focusOn(p, { kind: "agent", id: "nova" }),
               team: focusOn(p, { kind: "team", name: "Core" }), none: focusOn(p, null), line: focusOn(p, { kind: "link", from: "a", to: "b" }),
               gone: focusOn(p, { kind: "team", name: "Nope" }) };""", links, [], TEAM, apps=["files"])
    keys = sorted(L["key"] for L in got["p"]["lines"])
    assert keys == ["nova>files", "nova>main", "team:Core>files"]
    # A member: the team's line is bright, the outline and its members too, but not nova's own lines.
    assert got["member"]["lines"] == ["team:Core>files"] and got["member"]["teams"] == ["Core"]
    assert sorted(got["member"]["nodes"]) == ["files", "hazel", "main", "sora"]
    # An agent outside: its own lines, and the agents and outline they reach.
    assert sorted(got["outsider"]["lines"]) == ["nova>files", "nova>main"]
    # main is in the team: the outline holding it stays bright, the members beside it do not.
    assert sorted(got["outsider"]["nodes"]) == ["files", "main", "nova"] and got["outsider"]["teams"] == ["Core"]
    # A selected outline: its own lines and every link into or out of a member.
    assert sorted(got["team"]["lines"]) == ["nova>main", "team:Core>files"]
    assert got["none"] is None and got["line"] is None and got["gone"] is None


@needs_node
def test_teams_are_read_and_written_as_g1_froze_them():
    raw = [{"name": "Core", "members": ["main", "sora", "sora", "Bad Id"]}, {"name": "", "members": []},
           {"name": "x" * 41, "members": []}, {"name": "Core", "members": ["hazel"]}, "no", {"name": "Late", "members": "x"}]
    got = em_js("""return { read: parseTeams(%s), none: parseTeams(null),
        many: parseTeams(Array.apply(null, Array(20)).map(function(_, i) { return { name: "T" + i, members: [] } })).length };""" % json.dumps(raw), [], [], [])
    assert got["read"] == [{"name": "Core", "members": ["main", "sora"], "whole": False}] and got["none"] == [] and got["many"] == 16
    got = em_js("""var one = parseTeams([{ name: "Team 1", members: ["main", "sora"] }]);
      return { fresh: teamsTogether([], "main", "sora"), join: teamsTogether(one, "hazel", "sora"),
               pull: teamsTogether(one, "sora", "hazel"), asTeam: teamsTogether(one, "hazel", "team:Team 1"),
               noTeam: teamsTogether(one, "hazel", "team:Nope"), self: teamsTogether(one, "main", "main"),
               already: teamsTogether(one, "main", "sora"), moved: teamsTogether(teamsTogether(one, "hazel", "nova").teams, "hazel", "main"),
               left: teamsWithout(one, "main"), renamed: teamsRenamed(one, "Team 1", "Writers"),
               clash: teamsRenamed(teamsTogether(one, "hazel", "nova").teams, "Team 1", "Team 2"),
               badName: teamsRenamed(one, "Team 1", ""), gone: teamsDisbanded(one, "Team 1") };""", [], [], [])
    assert got["fresh"] == {"teams": [{"name": "Team 1", "members": ["sora", "main"]}], "name": "Team 1"}
    assert got["join"]["teams"] == [{"name": "Team 1", "members": ["main", "sora", "hazel"]}] and got["join"]["name"] == "Team 1"
    assert got["pull"]["teams"][0]["members"] == ["main", "sora", "hazel"]
    assert got["asTeam"]["teams"][0]["members"] == ["main", "sora", "hazel"]
    assert got["noTeam"]["name"] == "" and got["self"]["name"] == "" and got["already"]["name"] == ""
    # Moved from one team into another: the one it left has one member left, so it goes.
    assert got["moved"]["teams"] == [{"name": "Team 1", "members": ["main", "sora", "hazel"]}] or \
        [t["name"] for t in got["moved"]["teams"]] == ["Team 1"]
    assert got["left"] == [] and got["renamed"] == [{"name": "Writers", "members": ["main", "sora"]}]
    assert got["clash"][0]["name"] == "Team 1" and got["badName"][0]["name"] == "Team 1" and got["gone"] == []


@needs_node
def test_putting_an_agent_in_a_team_offers_the_teams_links_and_counts_them():
    members = TEAM[0]["members"]
    team_links = [_same(m, "files", ("ask", "delegate"), True) for m in members] + [_same(m, "nova", ("ask",)) for m in members] \
        + [_same("sora", "web", ("ask",))]
    got = em_js("""var p = plan();
      return { offer: offerFor(p, page.links, "Core", "atlas", page.quarantine, page.appIds, page.heldIds),
               kept: offerFor(p, page.links.concat([{ from: "atlas", to: "nova", allow: ["pass"], askFirst: false }]), "Core", "atlas",
                              page.quarantine, page.appIds, page.heldIds),
               self: offerFor(p, page.links, "Core", "nova", page.quarantine, page.appIds, page.heldIds),
               held: offerFor(p, page.links, "Core", "atlas", ["atlas"], page.appIds, page.heldIds),
               added: withLinksAdded(offerFor(p, page.links, "Core", "atlas", page.quarantine, page.appIds, page.heldIds)) };""",
                 team_links, [], TEAM, apps=["files", "web"], ids=("main", "sora", "hazel", "nova", "atlas"))
    assert sorted((l["to"], tuple(l["allow"]), l["askFirst"]) for l in got["offer"]) == [
        ("files", ("ask", "delegate"), True), ("nova", ("ask",), False)]
    assert all(l["from"] == "atlas" for l in got["offer"])
    # A link the newcomer already has to that agent is kept as it is and not offered again.
    assert [l["to"] for l in got["kept"]] == ["files"]
    assert [l["to"] for l in got["self"]] == ["files"]            # nova needs none to nova
    assert got["held"] == []
    assert len(got["added"]) == len(team_links) + 2
    # What it writes is a list the daemon takes.
    crew = Crew.from_raw(got["added"], [], apps=frozenset({"files", "web"}))
    assert crew.ok and crew.abilities("atlas", "files") == ["ask", "delegate"]


def test_what_is_drawn_comes_from_one_pure_function_of_the_saved_lists():
    """The map's lines and outlines are drawPlan's: it reads nothing but its
    arguments (and the page's constants), and the page hands it the saved
    links, the quarantine and the teams, and draws only what comes back."""
    src = PAGE.read_text()
    for name in ("drawPlan", "agreedSig", "outlineSig", "allowOn", "focusOn", "teamIn", "teamNamed"):
        body = _body(src, name)
        used = set(re.findall(r"\bpage\.(\w+)", body))
        assert used <= {"intoQuarantine", "intoApp"}, (name, used)
        assert "Qt." not in body and "Style." not in body, name
    assert "readonly property var plan: drawPlan(page.countingLinks, page.countingQuarantine, page.teams, page.appIds, page.inertIds, page.ids)" in src
    assert "countingLinks: page.savedLinks.map(countingLink)" in src and "countingQuarantine: page.savedQuarantine.concat(page.heldApart)" in src
    # Held, and what only the person may ask: a line into either is dashed.
    assert "inertIds: page.heldIds.concat(page.appIds.filter(function(id) { return page.isFocusedApp(id) }))" in src
    assert "model: page.plan.lines" in src and "model: page.plan.teams" in src
    # The old rule that hid labels past fourteen lines is gone: focus replaces it.
    assert "crowded" not in src and "drawable().length" not in src


def test_teams_are_written_in_one_function_and_links_only_through_commit():
    """crewTeams is put by writeTeams alone; a team's links (linking the outline,
    giving a new member the team's links, a team line's edits) are saved only by
    handing the whole list to commit(), which `agentvoice crew check` judges."""
    from qml_scan import scan
    s = scan(PAGE)
    found = [s.handler_of(m.start()) for m in re.finditer(r'\bput\("crewTeams"', s.nocomment)]
    assert found == ["function writeTeams"], found
    src = PAGE.read_text()
    for fn in ("linkTeam", "linkIntoTeam", "giveTeamLinks", "setLineAbility", "setLineAskFirst", "removeTeamLine"):
        body = _body(src, fn)
        assert "commit(" in body and "writeLinks(" not in body and 'put("crewLinks"' not in body, fn
    for fn in ("teamUp", "leaveTeam", "renameTeam", "disbandTeam"):
        body = _body(src, fn)
        assert "commit(" not in body and "writeLinks(" not in body, f"{fn}: a team grants nothing, so it writes no link"
    # Only the offer writes links, and only after the person says so (the button).
    assert "onClicked: page.giveTeamLinks()" in src and "giveTeamLinks()" not in _body(src, "teamUp")


def test_a_team_line_is_deleted_only_from_a_confirmation():
    src = PAGE.read_text()
    assert src.count("removeTeamLine(") == 2        # its definition and the one call
    block = src[src.index("id: deleteTeamLine"):]
    block = block[:block.index("\n      }\n")]
    assert "DangerButton" in src[src.rindex("DangerButton", 0, src.index("id: deleteTeamLine")):src.index("id: deleteTeamLine")]
    assert "onConfirmed: {\n          page.removeTeamLine(" in block


def test_the_outline_and_its_dot_take_tab_and_have_a_name():
    src = PAGE.read_text()
    for marker in ('objectName: "team:" + tname', 'objectName: "dot:team:" + tname'):
        block = src[src.index(marker):]
        block = block[:block.index("Keys.onPressed")]
        assert "activeFocusOnTab: true" in block and "Accessible.name:" in block and "Accessible.role: Accessible.Button" in block, marker


def test_every_team_name_is_drawn_as_plain_text():
    """A team's name is typed by the person, and an agent's label may be made
    of markup: where either goes into a Text, that Text says PlainText."""
    from qml_scan import scan
    s = scan(PAGE).nocomment
    seen = 0
    for needle in ("text: outline.tname", "text: page.teamSentence", "text: page.teamOffer && page.offerLinks.length ? page.offerText", "text: page.removalQuestion",
                   "text: trow.modelData.name", "text: teamInspector.team ?", "text: page.lineSentence"):
        for m in re.finditer(re.escape(needle), s):
            seen += 1
            before = s[:m.start()]
            assert "textFormat: Text.PlainText" in before[before.rindex("Text {"):], needle
    assert seen >= 5


# --- EM fix round 1 --------------------------------------------------------------------

def _core_to_nova(members=("main", "sora"), extra=()):
    return [_same(m, "nova") for m in members] + list(extra)


def test_the_map_is_drawn_from_what_is_saved_never_from_an_edit_waiting_for_the_check():
    src = PAGE.read_text()
    assert "readonly property var savedLinks: page.readLinks.links || []" in src
    assert "readonly property var savedQuarantine: page.readQuarantine.ids || []" in src
    assert "readonly property var readLinks: parseLinks(rawOf(\"crewLinks\"))" in src
    assert "readonly property var links: queue.length ?" in src, "the editors still build on the last queued edit"
    assert "page.queue" not in _body(src, "rawOf") and "page.links" not in _body(src, "drawPlan")
    plan_line = re.search(r"readonly property var plan: (.+)", src).group(1)
    assert "page.links" not in plan_line and "page.quarantine" not in plan_line


@needs_node
def test_a_pending_edit_is_not_drawn_as_saved_while_the_check_is_held_or_when_it_refuses():
    got = queue_js("""
      var IDS = ["main", "sora", "nova"], TEAMS = [{ name: "Core", members: ["main", "sora"] }];
      function saved() { return page.s.cfg.crewLinks || [] }
      Object.defineProperty(page, "links", { get: function() { return page.queue.length ? page.queue[page.queue.length - 1].crewLinks : saved() } });
      Object.defineProperty(page, "quarantine", { get: function() { return page.queue.length ? page.queue[page.queue.length - 1].crewQuarantine : [] } });
      Object.defineProperty(page, "plan", { get: function() { return drawPlan(saved(), page.s.cfg.crewQuarantine || [], TEAMS, [], [], IDS) } });
      page.readable = true; page.ids = IDS;
      page.labelOf = labelOf; page.heldIds = []; page.appIds = [];
      var out = {};
      linkTeam("Core", "nova");
      out.pendingLinks = page.links.length;                       // the editors see the queued edit
      out.heldLines = page.plan.lines.length; out.heldCount = page.plan.linkCount;     // check not answered yet
      finish(JSON.stringify({ ok: false, why: "no" }), 0);        // the check refuses
      out.refusedLines = page.plan.lines.length; out.refusedCount = page.plan.linkCount;
      out.refusedQueue = page.queue.length; out.refusedLinks = page.links.length;
      linkTeam("Core", "nova");
      finish(yes(), 0);                                           // the check agrees: saved
      out.savedLines = page.plan.lines.map(function(L) { return L.key }); out.savedCount = page.plan.linkCount;
      return out;""", {"crewLinks": [], "crewQuarantine": []},
                   extra=["teamNamed", "withTeamLink", "validId", "isQuarantined", "linkOf", "copyLinks", "linkTeam",
                          "sigOf", "teamEnd", "isTeamEnd", "agreedSig", "outlineSig", "drawPlan", "allowOn"])
    assert got["pendingLinks"] == 2, "the edit is queued"
    assert got["heldLines"] == 0 and got["heldCount"] == 0, "held: the drawing says nothing the saved links do not"
    assert got["refusedLines"] == 0 and got["refusedCount"] == 0 and got["refusedQueue"] == 0 and got["refusedLinks"] == 0
    assert got["savedLines"] == ["team:Core>nova"] and got["savedCount"] == 2


@needs_node
def test_a_team_write_changes_only_the_links_it_names():
    """Deleting a team line, or linking an outline, hands commit() the old list
    less or plus exactly the pairs the gesture names: nothing else is dropped or
    changed. (commit() also trims every list it is given, as it always has for
    every edit: the validator refuses a link out of a quarantined agent or a
    message into one, so a list holding one is trimmed to be saved at all.)"""
    old = [_same("main", "nova", ("ask", "delegate"), True), _same("sora", "nova", ("ask", "delegate"), True),
           _same("hazel", "atlas", ("ask",)), _same("atlas", "hazel", ("ask", "delegate")), _same("nova", "main", ("ask", "message")),
           _same("main", "hazel", ("ask",)), _same("sora", "atlas", ("ask", "pass"))]
    got = em_js("""
      var pairs = [{ from: "main", to: "nova" }, { from: "sora", to: "nova" }];
      page.isAppLike = function() { return false };
      var kept = trimmed(withoutLinks(pairs), []);
      var linked = trimmed(withTeamLink(["main", "sora", "hazel"], "nova"), []);
      page.heldIds = [];
      return { kept: kept, linked: linked };""", old, [], [], stubs="""
function copyLinks() { return page.links.map(function(l) { return { from: l.from, to: l.to, allow: l.allow.slice(), askFirst: l.askFirst === true } }) }
function isQuarantined(id) { return page.quarantine.indexOf(id) >= 0 }
""" + "\n".join(__import__("test_agents_page").function_source(PAGE, n) for n in ("trimmed",)))
    drop = {("main", "nova"), ("sora", "nova")}
    assert [(l["from"], l["to"]) for l in got["kept"]] == [(l["from"], l["to"]) for l in old if (l["from"], l["to"]) not in drop]
    assert [l for l in got["kept"]] == [l for l in old if (l["from"], l["to"]) not in drop], "nothing else changed"
    assert [(l["from"], l["to"]) for l in got["linked"]][: len(old)] == [(l["from"], l["to"]) for l in old]
    assert [(l["from"], l["to"]) for l in got["linked"]][len(old):] == [("hazel", "nova")], "only the member with none is added"
    # What the validator takes of the result is the result.
    from crew_links import check_write
    ok, why = check_write(got["kept"], [], ["main", "sora", "hazel", "nova", "atlas"])
    assert why == "" and ok["crewLinks"] == got["kept"]


@needs_node
def test_the_whole_list_trim_in_commit_is_the_pages_old_rule_for_every_edit_not_a_team_write_of_its_own():
    """A list with a link out of a quarantined agent cannot be saved (the validator
    refuses it), so commit() has always trimmed the whole list; a single-link
    delete drops it as much as a team line's. Pinned so it is not widened."""
    from crew_links import check_write
    held_out = [_same("hazel", "atlas", ("ask",)), _same("main", "nova"), _same("sora", "nova")]
    _, why = check_write(held_out, ["hazel"], ["main", "sora", "hazel", "nova", "atlas"])
    assert "quarantined" in why and "starts nothing" in why
    got = queue_js("""
      page.links = %s; page.quarantine = ["hazel"]; page.isAppLike = function() { return false };
      function copyLinks() { return page.links }
      commit(page.links.filter(function(l) { return !(l.from === "main" && l.to === "nova") }), ["hazel"], "one single link");
      return runs[0].crewLinks;""" % json.dumps(held_out), {"crewLinks": held_out, "crewQuarantine": ["hazel"]})
    assert [(l["from"], l["to"]) for l in got] == [("sora", "nova")], "a single-link delete drops it too"
    src = PAGE.read_text()
    assert src.count("var trimmedLinks = trimmed(") == 1 and "var trimmedLinks = trimmed(links, quarantine)" in _body(src, "commit"), "commit is the one place that saves a trimmed list"


@needs_node
def test_a_team_with_a_member_that_is_quarantined_claimed_or_malformed_is_only_a_group():
    links = _core_to_nova(("main", "sora")) + _inside(["main", "sora"], ("ask",))
    # Quarantined: Hazel has neither link and is out of the drawn team.
    got = em_js("return plan()", links, ["hazel"], [{"name": "Core", "members": ["main", "sora", "hazel"]}], ids=("main", "sora", "hazel", "nova"))
    t = got["teams"][0]
    assert t["whole"] is False and t["complete"] is False and t["members"] == ["main", "sora"]
    keys = sorted(L["key"] for L in got["lines"])
    assert not any(k.startswith("team:") or ">team:" in k for k in keys), keys
    assert {("main", "nova"), ("sora", "nova")} <= {(L["from"], L["to"]) for L in got["lines"]}, "each link is drawn from its own box"
    # Claimed twice: Other's sora is Core's, so Other is only a group and draws no team line.
    teams = [{"name": "Core", "members": ["main", "sora"]}, {"name": "Other", "members": ["sora", "hazel", "nova"]}]
    both = [_same("hazel", "main"), _same("nova", "main")]
    got = em_js("return plan()", both, [], teams, ids=("main", "sora", "hazel", "nova"))
    other = [t for t in got["teams"] if t["name"] == "Other"][0]
    assert other["whole"] is False and other["members"] == ["hazel", "nova"]
    assert not any(L["from"].startswith("team:Other") for L in got["lines"])
    assert {(L["from"], L["to"]) for L in got["lines"]} == {("hazel", "main"), ("nova", "main")}
    # Malformed: an entry that is no id (42) in the saved team.
    raw = [{"name": "Core", "members": ["main", "sora", 42]}]
    got = em_js("return plan()", _core_to_nova(("main", "sora")), [], raw)
    assert got["teams"][0]["whole"] is False and not any(L["from"].startswith("team:") for L in got["lines"])
    read = em_js("return parseTeams(%s)" % json.dumps(raw), [], [], [])
    assert read[0]["whole"] is False, "the saved team is read as having something that is no agent"
    # And the whole team still speaks for itself.
    got = em_js("return plan()", _core_to_nova(("main", "sora")), [], [{"name": "Core", "members": ["main", "sora"]}])
    assert got["teams"][0]["whole"] is True and [L["key"] for L in got["lines"]] == ["team:Core>nova"]


@needs_node
def test_the_whole_member_check_is_caught_when_it_is_weakened():
    links = _core_to_nova(("main", "sora"))
    teams = [{"name": "Core", "members": ["main", "sora", "hazel"]}]
    src = PAGE.read_text()
    assert src.count("if (!tl[i].whole) continue") == 2
    mutant = _mutated("if (!tl[i].whole) continue", "if ( tl[i].whole) continue")
    ok = em_js("return plan()", links, ["hazel"], teams)
    assert not any(L["from"].startswith("team:") for L in ok["lines"])
    bad = em_js("return plan()", links, ["hazel"], teams, src=mutant)
    assert any(L["from"].startswith("team:") for L in bad["lines"]), "the mutant is the bug this test is about"


@needs_node
def test_the_offer_is_worked_out_again_from_the_saved_links_when_shown_and_when_taken():
    members = ["main", "sora"]
    base = _core_to_nova(members)
    call = "return offerNow(page.links, page.quarantine, TEAMS, page.appIds, page.heldIds, IDS, 'Core', 'hazel')"
    team = [{"name": "Core", "members": members + ["hazel"]}]
    def offer(links, q=()):
        return em_js(call, links, list(q), team, ids=("main", "sora", "hazel", "nova", "atlas"))
    first = offer(base)
    assert [(o["from"], o["to"], o["allow"], o["askFirst"]) for o in first] == [("hazel", "nova", ["ask"], False)]
    # A source link became ask-first (and so no longer the same as the other: no team line).
    changed = [_same("main", "nova", ("ask",), True), _same("sora", "nova", ("ask",), True)]
    assert [(o["allow"], o["askFirst"]) for o in offer(changed)] == [(["ask"], True)], "what the team's line carries now"
    assert offer([_same("main", "nova", ("ask",), True), _same("sora", "nova", ("ask",), False)]) == [], "no line any more: nothing to give"
    assert offer(base + [_same("hazel", "nova")]) == [], "Hazel already has it"
    both = base + [_same("main", "atlas", ("ask", "delegate")), _same("sora", "atlas", ("ask", "delegate"))]
    assert len(offer(both)) == 2, "the count is the real one"
    src = PAGE.read_text()
    take = _body(src, "giveTeamLinks")
    assert "page.offerLinks" in take and "page.saving" in take and "o.links" not in take
    assert "page.teamOffer = offer.length ? { team: r.name, agent: a } : null" in src, "only who and where is kept, not what"
    prop = src[src.index("readonly property var offerLinks"):]
    prop = prop[:prop.index("  function giveTeamLinks")]
    assert "offerNow(page.savedLinks, page.savedQuarantine" in prop


@needs_node
def test_giving_the_links_writes_what_the_saved_links_say_at_that_moment():
    got = queue_js("""
      var IDS = ["main", "sora", "hazel", "nova"], TEAMS = [{ name: "Core", members: ["main", "sora", "hazel"] }];
      function saved() { return page.s.cfg.crewLinks || [] }
      Object.defineProperty(page, "links", { get: function() { return page.queue.length ? page.queue[page.queue.length - 1].crewLinks : saved() } });
      Object.defineProperty(page, "plan", { get: function() { return drawPlan(saved(), [], TEAMS, [], [], IDS) } });
      Object.defineProperty(page, "offerLinks", { get: function() { return offerNow(saved(), [], TEAMS, [], [], IDS, "Core", "hazel") } });
      Object.defineProperty(page, "saving", { get: function() { return page.queue.length > 0 } });
      page.readable = true; page.ids = IDS; page.labelOf = labelOf; page.quarantine = []; page.heldIds = []; page.appIds = [];
      page.teamOffer = { team: "Core", agent: "hazel" };
      var shown = page.offerLinks.length;
      // Before it is taken, a source link changes to ask first (written outside).
      page.s.cfg.crewLinks = [{ from: "main", to: "nova", allow: ["ask", "delegate"], askFirst: true },
                              { from: "sora", to: "nova", allow: ["ask", "delegate"], askFirst: true }];
      giveTeamLinks();
      var asked = runs[0] ? runs[0].crewLinks.filter(function(l) { return l.from === "hazel" }) : null;
      return { shown: shown, asked: asked, offerCleared: page.teamOffer === null };""",
                   {"crewLinks": [{"from": "main", "to": "nova", "allow": ["ask"], "askFirst": False},
                                  {"from": "sora", "to": "nova", "allow": ["ask"], "askFirst": False}], "crewQuarantine": []},
                   extra=["offerNow", "offerFor", "withLinksAdded", "teamsWithout", "teamsKept", "teamNamed", "giveTeamLinks",
                          "validId", "isQuarantined", "linkOf", "copyLinks", "sigOf", "teamEnd", "isTeamEnd", "agreedSig", "outlineSig",
                          "drawPlan", "allowOn"])
    assert got["shown"] == 1
    assert got["asked"] == [{"from": "hazel", "to": "nova", "allow": ["ask", "delegate"], "askFirst": True}]
    assert got["offerCleared"] is True


def _team_line_page(pairs_saved, selected, extra_setup=""):
    return f"""
      var IDS = ["main", "sora", "nova"], TEAMS = [{{ name: "Core", members: ["main", "sora"] }}];
      function saved() {{ return page.s.cfg.crewLinks || [] }}
      Object.defineProperty(page, "links", {{ get: function() {{ return page.queue.length ? page.queue[page.queue.length - 1].crewLinks : saved() }} }});
      Object.defineProperty(page, "savedLinks", {{ get: saved }}); page.savedQuarantine = []; page.isAppLike = function() {{ return false }};
      Object.defineProperty(page, "plan", {{ get: function() {{ return drawPlan(saved(), page.savedQuarantine, TEAMS, [], [], IDS) }} }});
      Object.defineProperty(page, "saving", {{ get: function() {{ return page.queue.length > 0 }} }});
      page.readable = true; page.ids = IDS; page.labelOf = labelOf; page.quarantine = []; page.heldIds = []; page.appIds = [];
      page.selected = {json.dumps(selected)};
      {extra_setup}
    """


_TEAM_LINE_FNS = ["trimLosses", "lossWords", "trimmed", "isAppLike", "selectedLine", "isTeamEnd", "lineRemoval", "removalQuestion", "removeTeamLine", "lineCover", "coverWords", "withoutLinks",
                  "copyLinks", "teamNamed", "sigOf", "teamEnd", "agreedSig", "outlineSig", "drawPlan", "allowOn"]


@needs_node
def test_a_team_line_is_deleted_as_it_was_asked_and_refused_if_the_links_changed_meanwhile():
    both_ways = [_same("main", "nova"), _same("sora", "nova"), _same("nova", "main"), _same("nova", "sora")]
    cfg = {"crewLinks": both_ways + [_same("sora", "main", ("message",))], "crewQuarantine": []}
    got = queue_js(_team_line_page(None, {"kind": "link", "from": "team:Core", "to": "nova"}) + """
      var line = selectedLine();
      var asked = lineRemoval(line, page.savedLinks, page.savedQuarantine);
      var out = { text: removalQuestion(asked), pairs: asked.pairs.map(function(p) { return p.from + ">" + p.to }).sort(), two: line.two };
      // Nothing changed: it deletes exactly those pairs.
      removeTeamLine(asked);
      out.sent = runs.length ? runs[0].crewLinks.map(function(l) { return l.from + ">" + l.to }).sort() : null;
      finish(JSON.stringify({ ok: false, why: "stop" }), 0);
      // Settings change while the confirmation is open: a member's link now says more.
      page.s.cfg.crewLinks = page.s.cfg.crewLinks.map(function(l) { return l.to === "nova" ? { from: l.from, to: l.to, allow: ["ask", "delegate"], askFirst: false } : l });
      out.stillThere = selectedLine() !== null;
      var before = runs.length;
      removeTeamLine(asked);
      out.refused = runs.length === before; out.note = page.saveNote;
      return out;""", cfg, extra=_TEAM_LINE_FNS)
    assert got["two"] is True
    assert got["pairs"] == ["main>nova", "nova>main", "nova>sora", "sora>nova"]
    assert got["text"] == "Delete 2 links from the agents in Core to Nova, one each and 2 links from Nova to the agents in Core, one each?"
    assert "four" not in got["text"].lower() and "from Core to Nova" not in got["text"]
    assert got["sent"] == ["sora>main"], "exactly those pairs, and the unrelated link is kept"
    assert got["stillThere"] is True, "the line is still drawn, only what it stands for changed"
    assert got["refused"] is True and got["note"].startswith("Not deleted"), got


def test_the_team_line_confirmation_fixes_what_it_asks_when_armed_and_disables_while_saving():
    src = PAGE.read_text()
    block = src[src.index("id: deleteTeamLine"):]
    block = block[:block.index("    // A drop in the zone")]
    assert "property var asked: null" in block and "onArmedChanged: if (armed) asked = page.lineRemoval(" in block
    assert "deleteTeamLine.armed ? deleteTeamLine.asked" in block and "page.removeTeamLine(deleteTeamLine.asked)" in block
    assert "enabled: !page.saving" in block and "onConfirmed:" in block
    body = _body(src, "removeTeamLine")
    assert "now.key !== asked.key" in body and "withoutLinks(asked.pairs)" in body and "selectedLine()" in body


@needs_node
def test_the_spoken_description_of_a_line_is_direction_true_and_never_says_the_same_when_it_may_not_be():
    plan_two = [_same(m, "nova", ("ask", "delegate")) for m in ("main", "sora")] + [_same("nova", m, ("ask", "delegate")) for m in ("main", "sora")]
    got = em_js("""
      var p = plan(), out = {};
      p.lines.forEach(function(L) { out[L.key] = lineSentence(L) });
      return out;""", plan_two, [], [{"name": "Core", "members": ["main", "sora"]}], ids=("main", "sora", "nova"))
    s = got["team:Core>nova"]
    assert "2 links from the agents in Core to Nova" in s and "2 links from Nova to the agents in Core" in s
    assert "one link from each" not in s
    incoming = [_same("nova", m, ("ask",)) for m in ("main", "sora")]
    got = em_js("return plan().lines.map(lineSentence)", incoming, [], [{"name": "Core", "members": ["main", "sora"]}], ids=("main", "sora", "nova"))
    assert got == ["Nova → Core: ask · 2 links from Nova to the agents in Core, one each"], got
    # A two-way single line says each way with that way's own wording, never "the same".
    got = em_js("""return plan().lines.map(lineSentence)""", [_same("main", "sora", ("ask",)), _same("sora", "main", ("ask",))], [], [], ids=("main", "sora"),
                stubs="function effectiveLineOn(a, b, links, q) { return a + ' to ' + b + ': ask, announces (' + a + \"'s level)\" + (links === page.savedLinks ? '' : ' QUEUED') }")
    assert len(got) == 1 and "main to sora: ask, announces (main's level)" in got[0] and "sora to main: ask, announces (sora's level)" in got[0]
    assert "the same" not in got[0]
    t = em_js("return teamSentence(plan().teams[0])", _core_to_nova(("main", "sora")), ["hazel"], [{"name": "Core", "members": ["main", "sora", "hazel"]}],
              stubs="")
    assert "only a group" in t and "its outline stands for none of the links" in t and "each link is drawn on its own" not in t
    t = em_js("return teamSentence(plan().teams[0])", [], [], [{"name": "Core", "members": ["main", "sora"]}], stubs="")
    assert "its outline stands for none of the links between them" in t and "drawn on its own" not in t


@needs_node
def test_the_spoken_description_of_an_ordinary_line_is_built_from_the_saved_lists_not_the_queued_edit():
    src = PAGE.read_text()
    body = _body(src, "lineSentence")
    assert "effectiveLineOn(L.from, L.to, page.savedLinks, page.savedQuarantine)" in body and "effectiveLine(" not in body
    got = queue_js("""
      page.queue = [{ crewLinks: [{ from: "main", to: "sora", allow: ["ask", "pass"], askFirst: false }], crewQuarantine: [] }];
      page.readable = true; page.heldIds = []; page.appIds = [];
      Object.defineProperty(page, "links", { get: function() { return page.queue[0].crewLinks } });
      Object.defineProperty(page, "quarantine", { get: function() { return [] } });
      page.savedLinks = [{ from: "main", to: "sora", allow: ["ask"], askFirst: false }]; page.savedQuarantine = [];
      levelOf = function() { return "announce" }; trustOf = function() { return "" }; isOff = function() { return false };
      page.isFocusedApp = isFocusedApp; page.appRowOf = appRowOf; page.canOpen = canOpen; page.appRows = []; page.heldLinks = {}; page.heldApart = [];
      page.countsAs = function(id, field, saved) { return saved }; contextOf = function() { return page.takes === false ? { acceptsWork: false } : null };
      var out = { said: lineSentence({ from: "main", to: "sora", two: false, links: [], allow: ["ask"] }),
                  queued: effectiveLine("main", "sora") };
      page.appRows = [{ id: "sora", state: "approved", backend: { focused: true } }];
      page.takes = false; page.appRows = []; out.asksOnly = effectiveLine("main", "sora"); page.takes = true;
      page.appRows = [{ id: "sora", state: "approved", backend: { focused: true } }];
      out.focused = effectiveLine("main", "sora");
      return out;""", {"crewLinks": [], "crewQuarantine": []},
                   extra=["effectiveLineOn", "effectiveLine", "lineSentence", "lineCover", "coverWords", "isTeamEnd", "allowOn",
                          "isFocusedApp", "appRowOf", "canOpen", "countingLink"])
    assert "nothing" in got["focused"] and "may be asked only by you" in got["focused"]
    assert "ask" in got["said"] and "pass" not in got["said"], got
    assert "pass" in got["queued"], "the editor's own line still follows the queued edit"
    assert "pass" not in got["asksOnly"] and "sora takes questions only" in got["asksOnly"].lower(), got


@needs_node
def test_a_confirmed_team_line_delete_says_what_else_the_trim_would_drop_and_other_team_writes_refuse():
    both = [_same("main", "nova"), _same("sora", "nova"), _same("hazel", "atlas", ("ask",))]
    cfg = {"crewLinks": both, "crewQuarantine": ["hazel"]}
    got = queue_js(_team_line_page(None, {"kind": "link", "from": "team:Core", "to": "nova"}) + """
      page.quarantine = ["hazel"]; page.savedQuarantine = ["hazel"]; page.s.cfg.crewQuarantine = ["hazel"];
      page.isAppLike = function() { return false }; page.heldIds = [];
      var asked = lineRemoval(selectedLine(), page.savedLinks, page.savedQuarantine);
      var out = { text: removalQuestion(asked), also: asked.also };
      // A link write that is not a delete refuses rather than drop it silently.
      page.intoApp = [];
      var next = withTeamLink(["main", "sora"], "atlas");
      out.note = writeLossNote(next);
      out.cleanNote = writeLossNote(withTeamLink(["main", "sora"], "hazel"));
      // Hazel is released while the question is open: what else would go has changed, so it is refused.
      page.savedQuarantine = []; page.quarantine = [];
      var before = runs.length;
      removeTeamLine(asked);
      out.refusedAfterRelease = runs.length === before;
      return out;""", cfg, extra=_TEAM_LINE_FNS + ["writeLossNote", "withTeamLink", "validId", "isQuarantined", "linkOf"])
    assert got["also"] == [{"from": "hazel", "to": "atlas", "why": "quarantined"}]
    assert got["text"].endswith("and also drop Hazel → Atlas, which can't be saved while Hazel is quarantined?"), got["text"]
    assert "Hazel → Atlas" in got["note"] and got["note"].startswith("Not saved: this would also drop")
    assert "Hazel → Atlas" in got["cleanNote"]
    assert got["refusedAfterRelease"] is True, "what else would be dropped is part of what was asked"


def test_every_team_write_checks_what_the_trim_would_also_drop_before_it_commits():
    src = PAGE.read_text()
    for fn in ("linkTeam", "linkIntoTeam", "giveTeamLinks", "setLineAbility", "setLineAskFirst"):
        body = _body(src, fn)
        assert "writeLossNote(" in body and body.index("writeLossNote(") < body.index("commit("), fn
    assert "now.key !== asked.key" in _body(src, "removeTeamLine") and "also: also" in _body(src, "lineRemoval")


@needs_node
def test_a_team_cannot_be_linked_to_its_own_member_from_the_dot_or_the_picker():
    got = queue_js(_team_line_page(None, None) + """
      page.isAppLike = function() { return false };
      linkTeam("Core", "main");
      var a = runs.length, note = page.saveNote;
      drawLink("team:Core", "sora");
      return { asked: a, note: note, selected: page.selected, runs: runs.length, note2: page.saveNote };""",
                   {"crewLinks": [], "crewQuarantine": []},
                   extra=["linkTeam", "drawLink", "teamNamed", "withTeamLink", "validId", "isQuarantined", "linkOf", "copyLinks",
                          "isTeamEnd", "sigOf", "teamEnd", "agreedSig", "outlineSig", "drawPlan", "allowOn"])
    assert got["asked"] == 0 and got["runs"] == 0 and got["selected"] is None
    assert "own member" in got["note"] and "own member" in got["note2"]
    src = PAGE.read_text()
    assert "t.members.indexOf(to) >= 0" in _body(src, "linkTeam") and "mine.members.indexOf(to) >= 0" in _body(src, "drawLink")


def test_the_team_line_editor_disables_message_and_pass_into_a_quarantined_agent():
    src = PAGE.read_text()
    block = src[src.index('id: teamLineInspector'):]
    block = block[:block.index("chipStates:")]
    assert "page.isQuarantined(to) && page.intoQuarantine.indexOf(a) < 0" in block and "disabledReason: why" in block


def test_the_keys_run_of_the_crew_preview_makes_a_team_and_reaches_every_control_by_tab():
    """`preview.sh --arg keys crew`: team, links and a selection, from the keyboard. The one
    place the script sets the focus is the first Tab stop (the throwaway window is never the active
    one); the outline, its dot and each control are reached by Tab presses."""
    t = (ROOT / "bench" / "preview" / "targets" / "crew.qml").read_text()
    assert 'mode === "keys" ? keySteps' in t
    keys = t[t.index("// --- keys:"):t.index("property var linkedSteps")]
    assert keys.count("forceActiveFocus()") == 1 and "first.forceActiveFocus()" in keys, "only the first Tab stop is focused by the script"
    for want in ('"team:" + nm', '"dot:team:" + nm', '"teamUp"', '"teamAddLinks"', '"agent:" + overlay.ids[1]', '"agent:" + overlay.ids[0]'):
        assert f"f.objectName === {want}" in t, want
    assert "Tab reaches" in t and "PREVIEW DONE" in t.split("property var keySteps")[1]


@needs_node
def test_link_inspector_only_offers_reverse_for_voice_agents():
    src = PAGE.read_text()
    button = src.split('readonly property bool there: linkInspector.from', 1)[1].split("onClicked:", 1)[0]
    show = re.search(r"\bvisible: (.+)", button)
    assert show, "the reverse control is always drawn"
    nobody = re.search(r'visible: (.*)\n[^\n]*\n[^\n]*\n\s*text: "There is only one agent', src).group(1)
    got = page_js(f"""
        function offered(to, there) {{
            var linkInspector = {{from: "main", to: to}};
            return {show.group(1)};
        }}
        page.ids = ["main"];
        page.selectedLink = () => null;
        return [offered("files", false), offered("web", false),
                offered("sora", false), offered("sora", true), {nobody}];
        """, [], [], apps=PAGE_APPS, held=PAGE_HELD)
    assert got == [False, False, True, True, False]
