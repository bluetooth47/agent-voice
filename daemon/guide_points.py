"""What the Guide may point at, and the one place its pointing is judged
(walkthrough plan W4, the point-at tool).

The Guide (W5) is a temporary agent with one extra MCP server,
`tour_mcp.py`, whose tools are `show`, `targets`, `clear` and `offer`. The
server only checks its arguments and sends `show`, `clear` and `offer` over
the daemon's call socket (`collab.CallListener`), where the kernel names the
calling process. The daemon then judges each call here, against what it
alone knows -- whether a permission card is up, whether the screen is
locked -- and publishes the result in `$RUNDIR/guide.json` (0600) for the
settings overlay and the bar widget to draw.

Nothing here acts. `show` lights a control and puts a note beside it;
`offer` puts a proposed value for a preference on screen. A setting changes
only when the person clicks the real control, or Apply on an offer card,
and Apply runs in the overlay with the same `s.put` the control uses (W5).
So the rules, each with a test in `tests/test_tour_mcp.py`:

- **targets come from the catalogue only**, built from `ui/TourSteps.js`
  and `ui/SettingsIndex.js`, which their own tests hold to objectNames
  that exist. An unknown id is refused, not guessed. Nothing on the real
  permission card is in either list (test_tour.py and test_tour_mcp.py);
- **a real card wins**: while one is up `show` and `offer` are refused, and
  a card arriving drops whatever was lit or offered (`Desk.on_up`);
- **locked means gone**: refused while locked, dropped when it locks;
- **at most one `show` a second**, so a looping model cannot strobe it;
- **the note is plain text**, control characters out, one line, at most
  NOTE_MAX characters;
- **only preferences can be offered** (GUIDE_OFFERABLE), never anything an
  agent would need to promote itself (NEVER_OFFERABLE), the value checked
  against the setting's schema in manifest.json -- and again by the
  overlay before it writes;
- **one offer at a time**.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import paths
from speech_text import safe_for_terminal

ROOT = Path(__file__).resolve().parent.parent
STEPS_JS = ROOT / "ui" / "TourSteps.js"
INDEX_JS = ROOT / "ui" / "SettingsIndex.js"
MANIFEST = ROOT / "manifest.json"

#: The Guide's agent id. Only a call from its own running turn is judged.
GUIDE_ID = "guide"
#: The tools that reach the daemon; `targets` is answered by the server.
TOOLS = ("show", "clear", "offer", "covered")
#: The most of a note, or of an offer's reason, that is drawn.
NOTE_MAX = 160
#: The least time between two `show`s.
SHOW_GAP_S = 1.0

#: The preferences the Guide may propose a value for. Each is a manifest key
#: whose only effect is on how Agent Voice sounds, listens or looks to the
#: person at the desk. Adding one is a decision: test_tour_mcp.py lists
#: them.
GUIDE_OFFERABLE = frozenset({
    # how it sounds
    "voice", "voiceSpeed", "speakReplies", "chimes", "narration", "narrationSilenceS",
    # what it is called and how it is woken
    "mainName", "phrase", "micThresholdDb", "adaptiveGate",
    # how a conversation runs
    "conversationMode", "followUpMs", "leadInMs", "trailingSilenceMs", "quickEndMs",
    "openMicIdleMin", "openMicAddressedOnly", "openMicAuto", "bargeIn", "bargeOnHeadset",
    # the readout
    "hud", "hudLingerMs", "hudSize", "hudKeepReply", "hudPosition", "hudTextSize",
})

#: Never offerable, whatever the list above says: what an agent would need to
#: promote itself or reach further (permission levels, tool, skill and MCP
#: switches, crew links and quarantine, launch extras, the project folder, the
#: endpoint), and what decides what is kept of the person's words (the
#: journal, saved chats) or who may wake it (the verifier). The guide can
#: light these and explain them; the person sets them by hand.
NEVER_OFFERABLE = frozenset({
    "permissions", "voiceAgents", "mainTools", "sharedTools", "mainSkillsOff",
    "communalSkills", "communalOff", "omarchySkill", "agentvoiceSkill",
    "desktopTools", "browserTools", "crewLinks", "crewQuarantine",
    "crewTeams", "appAgentApprovals",
    "mainCollaboration", "mainAcceptsWork", "mainChatSearch", "mainNotesWrite",
    "mainExtraArgs", "mainResume", "mainIdleTimeoutS", "mainWorkTimeoutS", "mainProgram",
    "agentInstructions", "agentModels", "agentEfforts",
    "projectDir", "endpointUrl", "endpointModel", "endpointIsAgent",
    "endpointTimeoutS", "endpointHistoryTurns",
    "logSpeech", "saveChats", "chatRetention", "chatSummaries", "keepHistory",
    "keepStats", "useVerifier", "engine", "owwModel", "model",
})

_PHRASE = re.compile(r"[a-z']+( [a-z']+){0,2}")
_ID = re.compile(r"(stop|setting|action):[A-Za-z0-9_-]{1,64}")


# --- the catalogue -------------------------------------------------------------------

def _json_block(path: Path, begin: str, end: str, var: str):
    text = path.read_text(encoding="utf-8")
    body = text.split(begin, 1)[1].split(end, 1)[0].strip()
    head = f"var {var} = "
    if not body.startswith(head) or not body.endswith(";"):
        raise ValueError(f"{path.name}: the list is not plain JSON")
    return json.loads(body[len(head):-1])


def _plain_title(title: str) -> str:
    return (str(title).replace("{name}", "your agent").replace("{phrase}", "the wake phrase")
            .replace("{agent}", "the agent"))


def steps() -> list[dict]:
    """The tour's stops, in order, as ui/TourSteps.js lists them."""
    return _json_block(STEPS_JS, "// BEGIN STEPS", "// END STEPS", "STEPS")


def catalogue() -> dict[str, dict]:
    """Every id the Guide may light, from the tour's stops and the settings
    index: {id: {surface, page, agent, tab, scope, targets, label}}.

    `targets` is TourMark's form: a list of lists of alternatives. A stop
    with nothing to light (the welcome, the finish) is left out. The
    practice card is in (W5): what it lights is the tour's own drawing of a
    card, never a real one, and its buttons answer nothing."""
    out: dict[str, dict] = {}
    for st in steps():
        if not st.get("targets"):
            continue
        out["stop:" + st["id"]] = {
            "surface": st["surface"], "page": st.get("page", ""),
            "agent": st.get("agent", ""), "tab": st.get("tab", ""),
            "scope": st.get("scope", ""), "targets": st["targets"],
            "label": _plain_title(st.get("title", st["id"])),
        }
    for e in _json_block(INDEX_JS, "// BEGIN ENTRIES", "// END ENTRIES", "ENTRIES"):
        if "key" in e:
            tid = "setting:" + e["key"]
        elif "action" in e:
            tid = "action:" + e["action"]
        else:
            continue                    # a field with no main twin: W5's
        if tid in out:
            continue
        # An entry that names its agent, else a main-agent field's (key +
        # field), is shown on that agent.
        agent = e.get("agent") or ("main" if "field" in e else "")
        out[tid] = {
            "surface": "overlay", "page": e["page"], "agent": agent, "tab": e.get("tab", ""),
            "scope": "agent-{agent}" if agent and e["page"] == "agents" else "",
            "targets": [[e["anchor"]]], "label": e["label"],
        }
    return out


def listing(cat: dict | None = None) -> list[dict]:
    """What `targets()` hands the Guide: id, where it is, its label."""
    cat = catalogue() if cat is None else cat
    return [{"id": k, "surface": v["surface"], "page": v["page"], "label": v["label"]}
            for k, v in cat.items()]


# --- what an offer may say -----------------------------------------------------------

def schema() -> dict[str, dict]:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {s["key"]: s for s in data["barWidget"]["schema"]}


def clean_note(text, limit: int = NOTE_MAX) -> str:
    """Plain text on one line: control characters out, runs of space made
    one, and at most `limit` characters (an ellipsis when cut)."""
    s = re.sub(r"\s+", " ", safe_for_terminal(str(text if text is not None else ""))).strip()
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def check_offer(key, value, sch: dict | None = None):
    """(value as it would be written, "") or (None, why not)."""
    if not isinstance(key, str) or key not in GUIDE_OFFERABLE or key in NEVER_OFFERABLE:
        return None, (f"“{safe_for_terminal(str(key))[:40]}” is not something the guide can "
                      f"offer to change. Point at it and say where to click instead.")
    spec = (sch if sch is not None else schema()).get(key)
    if spec is None:
        return None, f"{key} is not a setting here."
    kind = spec.get("type")
    if kind in ("bool", "boolean"):
        if isinstance(value, bool):
            return value, ""
        return None, f"{key} takes true or false."
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return None, f"{key} takes a whole number."
        lo, hi, step = spec.get("min"), spec.get("max"), spec.get("step", 1) or 1
        if lo is not None and value < lo or hi is not None and value > hi:
            return None, f"{key} goes from {lo} to {hi}."
        if lo is not None and (value - lo) % step:
            return None, f"{key} moves in steps of {step}."
        return value, ""
    if kind == "enum":
        options = [o.get("value") if isinstance(o, dict) else o for o in spec.get("options", [])]
        if value in options:
            return value, ""
        return None, f"{key} is one of: {', '.join(map(str, options))}."
    if kind == "string":
        if not isinstance(value, str):
            return None, f"{key} takes words."
        if key == "phrase":
            v = re.sub(r"\s+", " ", value.strip().lower())
            if _PHRASE.fullmatch(v) and len(v) <= 40:
                return v, ""
            return None, "A wake phrase is one to three plain words."
        if key == "mainName":
            v = re.sub(r"\s+", " ", safe_for_terminal(value)).strip()[:40].strip()
            if v:
                return v, ""
            return None, "A name needs at least one letter."
    return None, f"{key} cannot be offered."


# --- the pointer ---------------------------------------------------------------------

def state_path() -> Path:
    return paths.RUNTIME_DIR / "guide.json"


class Pointer:
    """The Guide's light and offer, as the daemon holds them. Every change is
    written to `path` at once; `seq` grows with each, so the overlay can tell
    a new `show` of the same target from the old one."""

    def __init__(self, path: Path | None = None, cards_pending=None, locked=None,
                 setting=None, clock=time.monotonic) -> None:
        self.path = path or state_path()
        self.cards_pending = cards_pending or (lambda: [])
        self.locked = locked or (lambda: False)
        #: The value a key has now, read fresh, for an offer's "from".
        self.setting = setting or (lambda key: None)
        self.clock = clock
        self._lock = threading.Lock()
        self.light: dict | None = None
        self.offer_up: dict | None = None
        self.seq = 0
        self._last_show = -1e9
        self._cat: dict | None = None
        #: The Guide's run (guide.Session) while it runs and after it ends,
        #: until the next one; None before any.
        self.session = None

    def cat(self) -> dict:
        if self._cat is None:
            self._cat = catalogue()
        return self._cat

    def _card_up(self) -> bool:
        try:
            return bool(self.cards_pending())
        except Exception:               # noqa: BLE001 -- unsure is a card
            return True

    def _is_locked(self) -> bool:
        try:
            return self.locked() is not False
        except Exception:               # noqa: BLE001 -- unsure is locked
            return True

    def _blocked(self) -> str:
        """Why nothing may be put on screen now, dropping what is there."""
        if self._is_locked():
            self._drop("lock")
            return "The screen is locked, so nothing can be shown."
        if self._card_up():
            self._drop("card")
            return ("A permission card is on screen. Wait while the person answers it, "
                    "then point again.")
        return ""

    def show(self, target, note="", program: str = "") -> tuple[bool, str]:
        if not isinstance(target, str) or not _ID.fullmatch(target):
            return False, "That is not a target id. Call targets() for the list."
        entry = self.cat().get(target)
        if entry is None:
            return False, f"There is no target “{target}”. Call targets() for the list."
        with self._lock:
            why = self._blocked()
            if why:
                return False, why
            now = self.clock()
            if now - self._last_show < SHOW_GAP_S:
                return False, "One thing at a time: wait a second before pointing again."
            self._last_show = now
            self.seq += 1
            self.light = {"id": target, **entry, "note": clean_note(note),
                          "program": clean_note(program, 40)}
            self._write()
        return True, f"Lit: {entry['label']}."

    def clear(self) -> tuple[bool, str]:
        with self._lock:
            if self.light is not None:
                self.seq += 1
                self.light = None
                self._write()
        return True, "Nothing is lit."

    def offer(self, key, value, why="") -> tuple[bool, str]:
        v, problem = check_offer(key, value)
        if problem:
            return False, problem
        with self._lock:
            blocked = self._blocked()
            if blocked:
                return False, blocked
            if self.offer_up is not None:
                return False, ("An offer is already on screen. Wait for the person to apply or "
                               "dismiss it.")
            spec = schema().get(key, {})
            try:
                current = self.setting(key)
            except Exception:           # noqa: BLE001 -- shown as unknown
                current = None
            self.seq += 1
            self.offer_up = {"key": key, "label": spec.get("label", key), "value": v,
                             "current": current, "why": clean_note(why),
                             "target": "setting:" + key}
            self._write()
        return True, ("Offered on screen. Nothing changes unless the person clicks Apply; "
                      "say what it would do and wait.")

    def covered(self, stop) -> tuple[bool, str]:
        """The Guide says it has covered a stop of the route, for the
        summary card. Refused when no Guide is running."""
        with self._lock:
            if self.session is None or self.session.ended:
                return False, "The guide is not running."
            ok, text = self.session.cover(stop)
            if ok:
                self.seq += 1
                self._write()
        return ok, text

    def begin(self, session) -> None:
        """A Guide run starts: nothing of the last one stays on screen."""
        with self._lock:
            self.session = session
            self.light = None
            self.offer_up = None
            self._last_show = -1e9
            self.seq += 1
            self._write()

    def finish(self, why: str, restored: str = "", chat_saved: bool = False) -> None:
        """The run ends: light and offer gone, the summary published."""
        with self._lock:
            if self.session is not None:
                self.session.end(why, restored, chat_saved)
            self.light = None
            self.offer_up = None
            self.seq += 1
            self._write(dropped="ended")

    def dismiss(self) -> None:
        """The offer card's Not now, Esc or Apply (the overlay wrote the
        value itself): the offer goes, so the Guide may make another."""
        with self._lock:
            if self.offer_up is not None:
                self.offer_up = None
                self.seq += 1
                self._write()

    def drop(self, reason: str) -> None:
        """A card, a lock, or the guide ending: everything off the screen."""
        with self._lock:
            self._drop(reason)

    def _drop(self, reason: str) -> None:
        if self.light is None and self.offer_up is None:
            return
        self.seq += 1
        self.light = None
        self.offer_up = None
        self._write(dropped=reason)

    def _write(self, dropped: str = "") -> None:
        body = {"seq": self.seq, "pid": os.getpid(), "light": self.light,
                "offer": self.offer_up, "dropped": dropped,
                "session": self.session.to_json() if self.session is not None else None}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.path.with_name(f".guide.{os.getpid()}.tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0),
                         0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(body, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def call(self, tool: str, args: dict, program: str = "") -> tuple[bool, str]:
        """One judged call from the Guide's own turn (collab routes it here).
        `program` is the daemon's word for what runs the Guide, never the
        model's: it is what the card's header says."""
        if tool == "show":
            return self.show(args.get("target"), args.get("note", ""), program)
        if tool == "clear":
            return self.clear()
        if tool == "offer":
            return self.offer(args.get("key"), args.get("value"), args.get("why", ""))
        if tool == "covered":
            return self.covered(args.get("stop"))
        return False, "No such tool."
