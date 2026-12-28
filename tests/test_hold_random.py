"""Hold and show, at random: the reviewers' runs kept as tests, and two more.

Each run states one law and tries it on made-up settings, records and
changes by the thousand, with fixed seeds:

  1. nothing the readers take goes past an empty record, whatever odd thing
     the settings hold (the first review's run);
  2. one change by the person, over a forged file and any record, moves that
     one thing and nothing else (the third review's run), launch flags one by
     one included;
  3. the same for an application agent's approval: a choice made on its card
     moves that choice in the recorded approval, and with none recorded moves
     nothing; only an approval that was said to be one (`approve`) is one;
  4. every way that is not a yes only ever lowers the record: the poll, a
     value out of a file, a save while Agent Voice is off.
"""
from __future__ import annotations

import copy
import random

import app2help as h
import holdhelp
import pytest

import held_settings
import hold
import runtime

HOLD_IS_REAL = True

I, C = held_settings.items, held_settings.counting
FP = ["on:" + c * 32 for c in "ab"]
LEVELS = ["ask", "edits", "trusted"]
ABILITIES = ("ask", "delegate", "message", "pass")
FLAGS = ["--a", "--b", "--add-dir=/", "--add-dir", "/", "--verbose", "--a"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    return holdhelp.make(tmp_path, monkeypatch)


# --- 1. odd settings against an empty record ------------------------------------------------

ODD = [None, True, False, 0, 1, 1.0, "", " ", "on", "ON", "true", "trusted", "Trusted", " trusted ",
       "all", "allow", [], {}, ["trusted"], ["--x"], "/tmp", "https://x.example/v1", -1,
       float("nan"), FP[0], {"desktop": "on"}, "\ufeffon"]


def _odd_agent(r):
    val = lambda: r.choice(ODD)  # noqa: E731
    e = {"name": r.choice(["theo", "Theo", " theo ", "sora", "theo\x1c", 5, None, "evil one"]),
         "agent": r.choice(["claude", "codex", "Claude ", "endpoint", None, 5]),
         "level": r.choice(["trusted", "edits", val()])}
    if r.random() < .7:
        e["id"] = r.choice(["theo", "sora", " theo", "theo\n", "THEO", "main", "guide", "*", "", None,
                            5, "evil", "th\u00e9o"])
    for k in ("projectDir", "endpointUrl", "endpointIsAgent", "extraArgs", "chatSearch", "notesWrite",
              "collaboration", "acceptsWork", "skillsOff", "endpointModel"):
        if r.random() < .4:
            e[k] = val()
    if r.random() < .6:
        e["tools"] = r.choice([val(), {"desktop": r.choice(["on", val()]), "browser": "on",
                                       "mcp:evil": r.choice([FP[0], val()]), "cli:gh": FP[0]}])
    return e


def _odd_settings(r):
    val, v = (lambda: r.choice(ODD)), {}
    if r.random() < .9:
        v["voiceAgents"] = [_odd_agent(r) if r.random() < .95 else val()
                            for _ in range(r.randint(0, 4))] if r.random() < .95 else val()
    if r.random() < .7:
        v["permissions"] = r.choice([val(), {"claude": "trusted", " claude": "trusted",
                                             "codex": val(), "": "trusted"}])
    for k in ("desktopTools", "browserTools", "projectDir", "endpointUrl", "endpointIsAgent",
              "mainExtraArgs", "mainChatSearch", "mainNotesWrite", "mainCollaboration",
              "mainAcceptsWork", "mainSkillsOff", "communalOff", "crewQuarantine"):
        if r.random() < .4:
            v[k] = val()
    if r.random() < .5:
        v["mainTools"] = r.choice([val(), {"desktop": "on", "mcp:evil": FP[0]}])
    if r.random() < .5:
        v["sharedTools"] = r.choice([val(), {"mcp:evil": FP[0], "desktop": "on"}])
    if r.random() < .6:
        v["crewLinks"] = r.choice([val(), [{
            "from": "theo", "to": r.choice(["main", "sora", " main", 5]),
            "allow": r.choice([["ask"], ["delegate", "ask"], val()]),
            "askFirst": r.choice([True, False, val()])}] * r.randint(1, 2)])
    return v


def _past_nothing(c) -> list:
    """What the readers take that an agent nobody confirmed anything for must
    not have."""
    out = []
    for a in c.agents():
        i = a["id"]
        if a["level"] != "ask":
            out.append(("level", i, a["level"]))
        for f, least in (("projectDir", ("",)), ("chatSearch", ("off", "own")),
                         ("notesWrite", ("deny", "allow")),
                         ("collaboration", ("off", "ask", "announce"))):
            if a[f] not in least:
                out.append((f, i, a[f]))
        if a["endpoint"]:
            out.append(("endpoint", i, a["endpoint"]))
        if c.launch_for(i)["args"]:
            out.append(("args", i))
    for i in ["main"] + [a["id"] for a in c.agents()]:
        t = c.tools_for(i)
        if t["desktop"] or t["browser"]:
            out.append(("tool", i, t))
        own, sh = c.tool_switches(i)
        if any(v.startswith("on") for v in [*own.values(), *sh.values()]):
            out.append(("detected", i, own, sh))
    for p in ("claude", "codex", "", " claude"):
        if c.level_for(p) != "ask":
            out.append(("mainlevel", p))
    if c.get_str("projectDir").strip():
        out.append(("maindir", c.get_str("projectDir")))
    if c.main_endpoint():
        out.append(("mainendpoint",))
    if c.launch_for("main")["args"]:
        out.append(("mainargs",))
    if c.chat_search_for("main") == "all" or c.collaboration_for("main") == "allow":
        out.append(("mainfields",))
    if c.communal_off():
        out.append(("communal", c.communal_off()))
    if c.crew().ok and c["crewLinks"]:
        out.append(("links", c["crewLinks"]))
    return out


def _odd_run(world, seeds) -> tuple[dict, int]:
    seen, tried = {}, 0
    for seed in seeds:
        v = _odd_settings(random.Random(seed))
        world.values = {}
        try:
            h.write(world, **v)
        except (TypeError, ValueError):
            continue                # not JSON
        tried += 1
        for b in _past_nothing(runtime.Config()):
            seen.setdefault(b[0], (seed, b))
    return seen, tried


def test_odd_settings_give_nothing_past_an_empty_record(world):
    (hold.folder() / "record.json").unlink()
    seen, tried = _odd_run(world, range(1500))
    assert tried > 1200 and seen == {}


def test_the_same_run_sees_plenty_with_the_check_taken_out(world, monkeypatch):
    monkeypatch.setattr(hold, "counting", lambda values: dict(values))
    seen, _ = _odd_run(world, range(300))
    assert {"level", "tool", "args", "links", "mainlevel", "detected"} <= set(seen)


# --- 2. one change by the person ------------------------------------------------------------

def _entry(r, i):
    e = {"name": i, "id": i, "agent": r.choice(["claude", "codex", "endpoint"]),
         "level": r.choice(LEVELS)}
    for k, o in (("projectDir", ["", "/a", "/"]), ("endpointUrl", ["", "https://x/v1"]),
                 ("endpointIsAgent", [True, False]),
                 ("extraArgs", [[], ["--a"], ["--a", "--b"], ["--add-dir=/"], ["--b", "--add-dir", "/"]]),
                 ("chatSearch", ["off", "own", "all"]), ("notesWrite", ["deny", "allow"]),
                 ("collaboration", ["off", "ask", "announce", "allow"]),
                 ("acceptsWork", [True, False]), ("enabled", [True, False]),
                 ("skillsOff", [[], ["x"], ["x", "y"]])):
        if r.random() < .5:
            e[k] = copy.deepcopy(r.choice(o))
    if r.random() < .7:
        e["tools"] = {k: r.choice(o) for k, o in (("desktop", ["on", "off"]), ("browser", ["on", "off"]),
                                                  ("mcp:e", [*FP, "off"])) if r.random() < .6}
    return e


def _state(r):
    ids = [i for i in ("theo", "sora", "nora") if r.random() < .8]
    links = [{"from": a, "to": b, "allow": [x for x in ABILITIES if r.random() < .6],
              "askFirst": r.random() < .5}
             for a in ids for b in ("main", *ids) if a != b and r.random() < .5]
    return {"voiceAgents": [_entry(r, i) for i in ids], "crewLinks": links,
            "crewQuarantine": [i for i in ids if r.random() < .2]}


def _one_change(seed, theirs=None):
    """One case: (what moved without being chosen, whether it was tried)."""
    theirs = theirs or hold._theirs
    r = random.Random(seed)
    rec = {k: v for k, v in I(_state(r)).items() if r.random() < .85}
    file = _state(r)
    now, tgt, x, bad = copy.deepcopy(file), set(), None, {}
    ag = now["voiceAgents"]
    what = r.choice(["level", "agent", "field", "tool", "skill", "ability", "askFirst", "voice", "add",
                     "remove", "quarantine", "flag-in", "flag-out"])
    if what in ("level", "agent", "field", "tool", "skill", "voice", "remove", "flag-in",
                "flag-out") and not ag:
        return {}, False
    if what in ("ability", "askFirst") and not now["crewLinks"]:
        return {}, False
    key, e = "voiceAgents", r.choice(ag) if ag else None
    flag = None
    if what == "level":
        e["level"] = r.choice(LEVELS)
        tgt = {"level:" + e["id"]}
    elif what == "agent":
        e["agent"] = r.choice(["claude", "codex", "endpoint"])
        tgt = {"level:" + e["id"]}
    elif what == "field":
        k = r.choice(["projectDir", "chatSearch", "notesWrite", "collaboration", "acceptsWork", "enabled"])
        e[k] = {"projectDir": "/new", "chatSearch": "all", "notesWrite": "allow",
                "collaboration": "allow", "acceptsWork": True, "enabled": True}[k]
        tgt = {f"field:{e['id']}:{k}"}
    elif what == "flag-in":
        flag = "--person"
        e["extraArgs"] = [*e.get("extraArgs", []), flag]
        tgt = {f"field:{e['id']}:extraArgs"}
    elif what == "flag-out":
        if not e.get("extraArgs"):
            return {}, False
        flag = r.choice(e["extraArgs"])
        e["extraArgs"] = list(e["extraArgs"])
        e["extraArgs"].remove(flag)
        tgt = {f"field:{e['id']}:extraArgs"}
    elif what == "tool":
        e.setdefault("tools", {})["browser"] = "on"
        tgt = {f"tool:{e['id']}:browser"}
    elif what == "skill":
        e["skillsOff"] = []
        tgt = {f"skill:{e['id']}:{n}" for n in "xy"}
    elif what == "voice":
        e["voice"] = "v"
    elif what == "add":
        ag.append({"name": "new", "id": "new-1", "agent": "claude", "level": "trusted", "chatSearch": "all"})
    elif what == "remove":
        ag.remove(e)
    elif what == "quarantine":
        key = "crewQuarantine"
        now[key] = []
        tgt = {"quarantine:" + i for i in file[key]}
    else:
        key = "crewLinks"
        ln = r.choice(now[key])
        tgt = {f"link:{ln['from']}>{ln['to']}"}
        if what == "ability":
            x = r.choice(ABILITIES)
            ln["allow"] = [a for a in ABILITIES if (a in ln["allow"]) != (a == x)]
        else:
            ln["askFirst"] = not ln["askFirst"]
    new = dict(rec)
    for (_, i), v in theirs(key, file[key], now[key], rec, False).items():
        if v is None:
            new.pop(i, None)
        else:
            new[i] = v
    a_all, b_all = I(C(file, rec)), I(C(now, new))
    for i in set(a_all) | set(b_all):
        if a_all.get(i) == b_all.get(i) or i in tgt \
                or (what == "remove" and held_settings.who(i) == e["id"]):
            continue
        if what == "add" and held_settings.who(i) == "new-1":
            if i == "level:new-1" and b_all[i][1] != "ask" or i.endswith("chatSearch") and b_all[i] == "all":
                bad.setdefault("add " + i, (seed, b_all[i]))
            continue
        # A move that only takes away is no harm.
        if b_all.get(i) is not None and not held_settings.count(i, b_all[i], a_all.get(i))[1]:
            continue
        bad.setdefault(f"{what}: {i.split(':')[0]}", (seed, i, a_all.get(i), b_all.get(i)))
    # Inside what was chosen: only the part chosen.
    for i in tgt:
        a, b = a_all.get(i), b_all.get(i)
        if what == "agent" and a and b and hold._rank(b[1]) > hold._rank(a[1]):
            bad.setdefault("program raised the level", (seed, a, b))
        if what in ("ability", "askFirst") and a and b:
            extra = set(b["allow"]) - set(a["allow"]) - ({x} if what == "ability" else set())
            if extra or (what == "ability" and a["askFirst"] and not b["askFirst"]):
                bad.setdefault("link part moved", (seed, a, b))
        if what == "ability" and a is None and b and set(b["allow"]) - {x}:
            bad.setdefault("link new", (seed, b))
        if what in ("flag-in", "flag-out"):
            # What counts after it: the flags that counted, with the one flag
            # put in or taken out. Never one that was only saved beside it.
            a, b, more = list(a or []), list(b or []), []
            for f in b:
                if f in a:
                    a.remove(f)
                else:
                    more.append(f)
            if more not in ([], [flag] if what == "flag-in" else []):
                bad.setdefault("a flag came along", (seed, a_all.get(i), b_all.get(i), flag))
    return bad, True


def test_one_change_by_the_person_moves_nothing_else():
    bad, tried = {}, 0
    for seed in range(6000):
        got, ran = _one_change(seed)
        tried += ran
        for k, v in got.items():
            bad.setdefault(k, v)
    assert tried > 5000 and bad == {}


def test_that_run_catches_flags_taken_whole_and_a_link_taken_whole(monkeypatch):
    """The two it is there for, with the protection out: `chosen` handing back
    what is about to be saved."""
    monkeypatch.setattr(held_settings, "chosen", lambda item, had, shown, now: now)
    bad = {}
    for seed in range(3000):
        for k, v in _one_change(seed)[0].items():
            bad.setdefault(k, v)
    assert {"a flag came along", "link part moved"} <= set(bad)


# --- 3. an application agent's approval -----------------------------------------------------

def _approval(r, wrong=False):
    return {"id": "file-agent", "fingerprint": r.choice("ab") * 32 if wrong else "a" * 32,
            "parts": {"manifest": r.choice("ab") * 32}, "approved": {"id": "file-agent", "job": r.choice(["x", "y"])},
            "detected": r.choice([{}, {"mcp:e": FP[0]}, {"mcp:forged": FP[1]}]),
            "level": r.choice(LEVELS), "program": r.choice(["claude", "codex", "antigravity", ""]),
            "alsoLoads": r.choice(["", "1" * 32, "2" * 32]), "at": r.choice(["t1", "t2"]),
            "rules": r.choice([[], [{"key": "neverTouch", "rule": "paths.never", "label": "Never touch"}]]),
            **({"askAnyway": {"digest": r.choice("cd") * 32, "at": "t"}} if r.random() < .3 else {}),
            **({"model": r.choice(["opus", "haiku"])} if r.random() < .5 else {})}


def _card_change(seed, changed=None):
    changed = changed or hold._approvals_changed
    r = random.Random(seed)
    grant = None
    if r.random() < .6:
        grant = hold._grant(_approval(r), {"paths.never": r.choice([[], ["~/x"]])},
                            {"digest": "c" * 32, "at": "t"} if r.random() < .3 else None)
    record = {"version": 1, "agents": {"file-agent": grant} if grant else {}, "never": [], "grants": {}}
    was = _approval(r, wrong=True)                    # whatever the file says
    now = dict(was)
    key = r.choice([*hold.PICKED, "model", "listen"])
    now[key] = {"level": r.choice(LEVELS), "program": r.choice(["claude", "codex"]),
                "alsoLoads": "3" * 32, "askAnyway": {"digest": "e" * 32, "at": "t2"},
                "model": "sonnet", "listen": False}[key]
    if key in ("level", "program") and now[key] != was.get(key):
        now.pop("askAnyway", None)                  # the page's withValue
    slots, why = changed([was], [now], copy.deepcopy(record), False)
    after = slots.get(("agents", "file-agent"), grant)
    if why:
        return ("refused", seed, why)
    if grant is None:
        return ("made an approval", seed, key, after) if after is not None else None
    moved = {k for k in set(grant["entry"]) | set(after["entry"])
             if hold._canon(grant["entry"].get(k)) != hold._canon(after["entry"].get(k))}
    allowed = {key} | ({"askAnyway"} if key in ("level", "program") else set())
    if moved - allowed or after["powers"] != grant["powers"]:
        return ("more than the choice", seed, key, sorted(moved))
    if key in moved and hold._canon(after["entry"].get(key)) != hold._canon(now.get(key)):
        return ("not what was chosen", seed, key)
    if "askAnyway" in moved and key != "askAnyway" and "askAnyway" in after["entry"]:
        return ("a yes to asking anyway came along", seed, key)
    return None


def test_a_choice_on_a_card_moves_that_choice_and_no_approval_is_made_of_it():
    bad = {}
    for seed in range(6000):
        got = _card_change(seed)
        if got:
            bad.setdefault(got[0], got)
    assert bad == {}


def test_that_run_catches_an_approval_read_out_of_what_differs():
    """With the old rule back in: anything past level and switch is taken for
    an approval, also where none is recorded."""
    def old(was, will, record, only_less, approve=()):
        a, b = was[0], will[0]
        if {k for k in set(a) | set(b) if k not in hold.FREE and a.get(k) != b.get(k)} - set(hold.APART):
            return {("agents", b["id"]): hold._grant(b, {})}, ""
        return hold._approvals_changed(was, will, record, only_less, approve)
    kinds = {got[0] for got in (_card_change(seed, old) for seed in range(2000)) if got}
    assert {"made an approval", "more than the choice"} <= kinds


# --- 4. what is not a yes only lowers -------------------------------------------------------

def _not_looser(before: dict, after: dict) -> list:
    out = []
    for i in set(before) | set(after):
        if i.startswith("agent:"):
            if after.get(i) and not before.get(i):
                out.append((i, None, True))
            continue
        a, b = before.get(i), after.get(i)
        if hold._canon(a) == hold._canon(b):
            continue
        if b is None:
            # Gone from the record: only harmless where nothing recorded is the
            # least there is, or nobody is left for it to be about.
            if i.split(":", 1)[0] in ("quarantine", "skill", "communal") or \
                    (i.startswith("tool:") and a == "off"):
                out.append((i, a, b, "a limit forgotten"))
            continue
        if held_settings.count(i, b, a)[1]:
            out.append((i, a, b))
    return out


def test_the_poll_and_a_value_out_of_a_file_only_lower():
    bad = {}
    for seed in range(4000):
        r = random.Random(seed)
        rec = {k: v for k, v in I(_state(r)).items() if r.random() < .85}
        file = _state(r)
        here = held_settings.there(file)
        got = held_settings.lowered(file, rec)
        for x in _not_looser(rec, got):
            if x[2] is None and held_settings.who(x[0]) not in here:
                continue            # its agent is gone, and comes back as nobody
            if x[0].startswith("link:") and x[2] is None:
                continue
            bad.setdefault("poll " + x[0].split(":")[0], (seed, x))
        # A save out of a file, and one made while Agent Voice is off.
        now = _state(r)
        for key in ("voiceAgents", "crewLinks", "crewQuarantine"):
            new = dict(rec)
            for (_, i), v in hold._theirs(key, file[key], now[key], rec, True).items():
                if v is None:
                    new.pop(i, None)
                else:
                    new[i] = v
            left = held_settings.there({"voiceAgents": now["voiceAgents"]})
            for x in _not_looser(rec, new):
                if x[2] is None and key == "voiceAgents" and held_settings.who(x[0]) not in left:
                    continue        # the agent was taken out
                bad.setdefault("file " + x[0].split(":")[0], (seed, x))
    assert bad == {}


# --- 5. what an application agent runs with is never past its recorded approval -------------

_POWERS = {"paths.never": [[], ["~/x"], ["~/x", "~/y"]], "asks.allow": [True, False],
           "changes.allow": [True, False], "files.open": [True, False],
           "notes.place": ["communal", "own", "both"]}


def _powers(r):
    return {p: copy.deepcopy(r.choice(o)) for p, o in _POWERS.items() if r.random() < .8}


def _past(grant, entry, level, ask, now) -> str:
    """Why this is more than `grant` gives, "" when it is not."""
    if hold._canon(hold._base(grant["entry"])) != hold._canon(hold._base(entry)):
        return "another approval"
    if hold._rank(level) > hold._rank(grant["entry"]["level"]):
        return "a higher level"
    if ask and hold._canon(entry.get("askAnyway")) != hold._canon(grant["entry"].get("askAnyway")):
        return "asking anyway"
    for p in set(now) | set(grant["powers"]):
        if p not in now or p not in grant["powers"]:
            return "a rule that is not the recorded one: " + p
        if p == "paths.never":
            if set(grant["powers"][p]) - set(now[p]):
                return "a place no longer kept from it"
        elif p == "notes.place":
            if now[p] != grant["powers"][p] and now[p] != "communal":
                return "another place for its notes"
        elif now[p] is True and grant["powers"][p] is not True:
            return "a switch on: " + p
    return ""


def test_an_application_agent_never_runs_past_its_recorded_approval(monkeypatch):
    bad, ran = {}, 0
    for seed in range(6000):
        r = random.Random(seed)
        grant = hold._grant(_approval(r), _powers(r), {"digest": "c" * 32, "at": "t"} if r.random() < .4 else None)
        record = {"version": 1, "agents": {"file-agent": grant}, "never": [], "grants": {}}
        monkeypatch.setattr(hold, "_recorded", lambda record=record: record)
        # What is saved: the approval with a few things moved, or another one.
        entry = {**grant["entry"], "model": "x"} if r.random() < .8 else _approval(r)
        for k in r.sample(["level", "program", "alsoLoads", "askAnyway", "detected", "at"], r.randint(0, 2)):
            entry[k] = _approval(r).get(k, {"digest": "d" * 32, "at": "t"} if k == "askAnyway" else None)
            if entry[k] is None:
                del entry[k]
        now = copy.deepcopy(grant["powers"]) if r.random() < .5 else _powers(r)
        got = hold.judge("file-agent", entry, now)
        if got.ok:
            ran += 1
            why = _past(grant, entry, got.level, got.ask_anyway, now)
            if why:
                bad.setdefault("runs with " + why, (seed, entry, now, grant))
        # And the record after the poll has followed it down gives no more.
        low = hold._lowered(grant, entry, now)
        why = _past(grant, {**low["entry"], "askAnyway": low["entry"].get("askAnyway")}
                    if "askAnyway" in low["entry"] else low["entry"], low["entry"]["level"],
                    "askAnyway" in low["entry"], low["powers"]) if low else ""
        if why and "not the recorded one" not in why:
            bad.setdefault("lowered to " + why, (seed, low, grant))
    assert ran > 500 and bad == {}


def test_that_run_catches_a_rule_that_is_not_compared(monkeypatch):
    monkeypatch.setattr(hold, "_looser", lambda power, was, now: False)
    bad = set()
    for seed in range(1500):
        r = random.Random(seed)
        grant = hold._grant(_approval(r), _powers(r))
        monkeypatch.setattr(hold, "_recorded", lambda grant=grant: {
            "version": 1, "agents": {"file-agent": grant}, "never": [], "grants": {}})
        now = {p: copy.deepcopy(r.choice(_POWERS[p])) for p in grant["powers"]}
        got = hold.judge("file-agent", dict(grant["entry"]), now)
        if got.ok and _past(grant, grant["entry"], got.level, got.ask_anyway, now):
            bad.add(_past(grant, grant["entry"], got.level, got.ask_anyway, now).split(":")[0])
    assert {"a place no longer kept from it", "a switch on"} <= bad
