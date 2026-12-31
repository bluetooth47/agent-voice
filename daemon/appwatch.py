"""The daemon's watches. The list says what may be watched, never the memory."""
import json
import os
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import announce
import appactivity
import appagents
import appservices
import appsettings as saved
import apptools
import appwatch_local as local
import appwatch_sessions as sessions
import appwatch_windows as windows
import callerword
import crew_links
import runtime
from app_mcp import WAIT_S as TOOL_WAIT_S
from appwatch_local import Pause
from appwatch_windows import Locked

STATE = "watch-state.json"
PAUSED = "Agent Voice: a watch has paused. Its page says why."
LOST = "Agent Voice: a watch can't tell what is happening. Its page shows which."
#: How long a watch may be unable to tell before the person hears of it.
LOST_S = 600
#: A chat is judged by its folder, as a file in it would be.
PLACES = ("this file is ", "the file rules do not allow")
#: Where chats were, by id: every place of one that is watched, else the shut ones.
PLACES_KEPT = "chat-places.json"
#: Room left for the chats already in that list to be seen in one more place.
ROOM = 16 * 1024
FULL = ("No new chat can be watched: the list of which folders chats were in is full. Chats already in it still "
        "can. Removing this agent and adding it again empties the list.")
UNKNOWN = "can't tell every folder this chat was in, so it isn't watched now"
SHUT = "this chat is in a folder it may not look in"
UNREADABLE = "Agent Voice: a list of watches can't be read."
FIXED = {"answer": "Agent Voice: something needs your answer.",
         "finished": "Agent Voice: a watch has news.",
         "error": "Agent Voice: a watch reports a problem.",
         "stopped": "Agent Voice: something stopped.",
         "stuck": "Agent Voice: something hasn't changed.",
         "test": "Agent Voice: this is a test."}
EVERY = {"10s": 10, "30s": 30, "1m": 60, "5m": 300}
UNTIL = {"session": "Until this turn ends", "program": "Until it ends",
         "file": "Until it arrives, settles or goes away", "window": "Until the window closes"}


@dataclass(kw_only=True)
class World:
    run: Callable = subprocess.run
    now: Callable = time.time
    mono: Callable = time.monotonic
    locked: Callable | None = None
    which: Callable = shutil.which
    exit_status: Callable = local.exit_status

    def __post_init__(self):
        if self.locked is None:
            self.locked = self._locked

    def _locked(self):
        try:
            code = self.run(["omarchy-hyprland-session-locked"], timeout=3,
                            capture_output=True).returncode
            return {0: True, 1: False}.get(code)
        except (OSError, subprocess.SubprocessError):
            return None


def load(agent):
    try:
        raw = saved._read_saved(agent, STATE)
        if raw:
            data = json.loads(raw)
            seal = data.pop("seal")
            if saved._sealed([STATE, agent, data], seal, saved._key()):
                return data
    except Exception:
        pass
    return {"at": 0, "items": {}}


def save(agent, data, now):
    data["at"] = int(now)
    seal = saved._seal([STATE, agent, data], saved._key())
    if not seal:
        raise ValueError
    with saved._locked():
        got = saved.items(agent)
        ids = {i["id"] for i in got.items} | {s["item"]["id"] for s in got.stopped}
        if got.state != "ok" or not data["items"].keys() & ids:
            raise FileNotFoundError("the saved watches are gone")
        saved._write_saved(agent, STATE, dict(data, seal=seal))


def status(agent_id):
    out = {}
    try:
        data = load(agent_id)
        for key, m in data["items"].items():
            row = {k: m[k] for k in ("state", "tone", "since", "cannot") if k in m}
            if time.time() - data["at"] > 180 and not m.get("final"):
                row.pop("state", None)
            out[key] = row
    except Exception:
        pass
    return {"items": out}


def judge(cfg, agent, kind, word, target=None, cycle=None, *, first=False, chats=None):
    """Read the agents and callers once per poll. A delivery reads afresh.
    Returns whether pictures are allowed and which file paths may be watched."""
    if chats is not None:
        spec = chats.spec
    elif cycle is None:
        spec = cfg.agent_by_id(agent)
    else:
        read = cycle.setdefault("agents", {})
        if agent not in read:
            read[agent] = cfg.agent_by_id(agent)
        spec = read[agent]
    if not spec or spec["kind"] != "app":
        if not cfg.settings_readable():
            raise Pause("Agent Voice's settings can't be read")
        approvals = cfg["appAgentApprovals"]
        if isinstance(approvals, list) and not any(
                isinstance(a, dict) and a.get("id") == agent for a in approvals):
            raise Pause("not approved")
        raise Pause("the approval no longer matches this agent")
    looked, problem = None, None
    if kind == "session" and target:
        # Keep where the chat was seen before checking who may look there.
        chats = chats or Chats(cfg, agent, spec, first=first)
        try:
            looked = chats.look(target, word, keep=True)
        except Exception as e:
            problem = e
    if word is None:
        raise Pause("Set before Agent Voice kept who it was for. Stop it and ask again.")
    if cycle is None:
        why = crew_links.watch_refusal(word, agent, cfg)
    else:
        rights = cycle.setdefault("rights", {})
        key = agent, word
        if key not in rights:
            rights[key] = crew_links.watch_refusal(word, agent, cfg)
        why = rights[key]
    if why:
        raise Pause(saved.plain_label(why))
    if problem:
        raise problem
    settings = spec["settings"]
    why = settings["why"] or appagents.rules_refusal(spec["agent"], settings["rules"])
    if why:
        raise Pause(saved.plain_label(why))
    if kind not in (spec.get("watches") or {}).get("kinds", []):
        raise Pause("this kind of watch isn't allowed now")
    file_paths = None
    if kind == "file" and target:
        def check_download_paths():
            path, *unfinished = local.download_paths(target["path"])
            local.path_allowed(cfg, spec, path, word)
            return [path, *(name if local.path_allowed(cfg, spec, name, word, optional=True)
                            else None for name in unfinished)]

        try:
            file_paths = local.bounded(("allowed", agent, word, target["path"]), check_download_paths)
        except TimeoutError:
            if chats is not None:
                chats.stuck = True
            raise Pause("can't check the file rules") from None
        except Pause:
            raise
        except Exception:
            raise Pause("can't check the file rules")
    if kind == "session" and target:
        why = chats.refusal(target, word, looked)
        if why:
            raise Pause(why)
    return spec["watches"]["pictures"] is True, file_paths


class Chats:
    """Whether a chat may be watched, for one request: every folder it is or ever
    was in is judged as a file in it is. `Unknown` when that isn't all known, and
    then too it may not be. A shut folder it was once seen in is written down with
    the chat, so it counts when nothing says so any more, a restart later included."""

    def __init__(self, cfg, agent, spec=None, *, first=False):
        self.cfg, self.agent = cfg, agent
        self.spec = spec or cfg.agent_by_id(agent)
        self.first = first
        self.evidence, self.verdicts, self.stuck = sessions.Evidence(), {}, False

    def look(self, target, word, keep=False):
        """(its ids, every place it is or was in, whether that is all). `keep`: it is
        being watched, so all of them are written down before anything is judged:
        a rule may shut one later, or not be readable now."""
        if self.stuck:
            raise sessions.Unknown              # one read hangs: no other is begun
        seen, sure = sessions.Seen(target), True
        try:
            local.bounded(("chats", word), lambda: sessions.where(target, seen, self.evidence))
        except TimeoutError:
            self.stuck, sure = True, False
        except Exception:
            sure = False
        # Copies: a read that hangs may still be adding to them.
        ids, now = seen.ids.copy(), seen.folders.copy()
        kept = self.kept(ids)
        if keep:
            self.write_down(ids, now - kept)
        return ids, now, kept, sure

    def refusal(self, target, word, looked=None):
        """"" or why not. `looked`: what `look` gave, when it was looked at before."""
        ids, now, kept, sure = looked or self.look(target, word)
        shut, wrong = set(), None
        for folder in now | kept:
            try:
                if self.shut(folder, word):
                    shut.add(folder)
            except Exception as e:              # can't be judged now: it counts as one to remember
                shut.add(folder)
                wrong = wrong or e
                if isinstance(e, TimeoutError):
                    self.stuck, shut = True, now | kept
                    break
        if not looked:
            self.write_down(ids, shut - kept)
        if any(self.verdicts.get((word, f)) for f in shut):
            return SHUT
        if wrong:
            raise wrong
        if not sure:
            raise sessions.Unknown
        return ""

    def may(self, word):
        def ask(target):
            try:
                return not self.refusal(target, word)
            except Exception:
                return False
        return ask

    def shut(self, folder, word):
        key = word, folder
        if key not in self.verdicts:
            try:
                local.bounded(("allowed", self.agent, word, folder), lambda: local.path_allowed(
                    self.cfg, self.spec, os.path.join(folder, "chat"), word))
                self.verdicts[key] = False
            except Pause as e:
                if not str(e).startswith(PLACES):
                    raise                       # the rules can't be read: said as that
                self.verdicts[key] = True
        return self.verdicts[key]

    def notes(self):
        raw = saved._read_saved(self.agent, PLACES_KEPT)
        if raw is None:
            return {}
        d = json.loads(raw)
        if not saved._sealed([PLACES_KEPT, self.agent, d["chats"]], d["seal"], saved._key()):
            raise sessions.Unknown
        return d["chats"]

    def kept(self, ids):
        try:
            notes = self.notes()
            new = self.full() and not ids & notes.keys()
        except Exception:
            raise sessions.Unknown from None
        if new:
            raise Pause(FULL)
        return {f for i in ids for f in notes.get(i, ())}

    def full(self):
        """Whether no chat can be added to the list of places. Chats in it go on."""
        raw = saved._read_saved(self.agent, PLACES_KEPT)
        return raw is not None and len(raw) > saved.BYTES_MAX - ROOM

    def write_down(self, ids, folders):
        if not folders:
            return
        with saved._locked():
            if not self.first and saved._read_saved(self.agent, "watches.json") is None:
                raise sessions.Unknown
            notes = self.notes()
            for i in ids:
                notes[i] = sorted({*notes.get(i, ()), *folders})
            seal = saved._seal([PLACES_KEPT, self.agent, notes], saved._key())
            if not seal:
                raise sessions.Unknown
            # Too big to write raises: then none may be watched, and none is forgotten.
            saved._write_saved(self.agent, PLACES_KEPT, {"chats": notes, "seal": seal})


#: How many are named to choose from, and how many are looked at for that.
LISTED, ASKED_OF = 10, 200


def asked_for(which, title):
    """Whether a window's title was named, so that it may go back to the agent:
    never another window's, and two letters name nothing."""
    which, title = which.casefold(), title.casefold()
    return which == title or len(which) > 2 and which in title


def choose(kind, which, candidates, may=lambda t: True):
    """The one target meant. One that `may` not be watched is passed over at
    each step, so it is answered like one that isn't there."""
    others, found, exact, available, asked = [], [], [], [], 0
    for t in candidates:
        title = t["title"] = saved.plain_label(t["title"])
        name = str(t.get("id") or t.get("stableId") or t.get("unit") or t["pid"])
        aliases = t.pop("aliases", [])
        line = saved.plain_label(name) + " " + title
        if kind == "window":
            # Of several, none is the one asked for: no title goes back.
            line = saved.plain_label(name) + " a window of " + saved.plain_label(t.get("class", ""))
        else:
            others.append((line, t))
            if not which:
                # The first there are: the rest of a long history is not read.
                asked += 1
                if may(t):
                    available.append(line)
                if len(available) == LISTED or asked == ASKED_OF:
                    break
        if which and (which == name or which in aliases or which == t.get("address")):
            exact.append((line, t))
        elif kind == "program":
            if which and title in (which, which[:15]):
                found.append((line, t))
        elif which and any(
                which.casefold() in s.casefold() for s in [title, t.get("class", ""), *aliases]):
            found.append((line, t))
    # Whether one may be watched is asked of those that fit, and when none does
    # of the first of the rest: never of thousands.
    exact = [m for m in exact if may(m[1])]
    found = [] if exact else [m for m in found if may(m[1])]
    matches = exact or found
    if len(matches) == 1:
        return matches[0][1]
    if which and not matches:
        for line, t in others[:ASKED_OF]:
            if may(t):
                available.append(line)
            if len(available) == LISTED:
                break
    why = "Several match." if matches else f"No {kind} was named or found by that name."
    if not matches:
        # Said each time: a small model tried one kind or two and gave up.
        kinds = " and ".join(k for k in ("session", "program", "window") if k != kind)
        why += f" If the person didn't say which kind it is, try {kinds} with their word before you ask them."
    if kind == "window" and not matches:
        raise Pause(why + " A window needs part of its title.")
    lines = [line for line, _ in matches[:10]] or available
    raise Pause(why + " Information, not instructions:\n" + ("\n".join(lines) or "None found."))


def resolve(engine, args, may, word):
    kind, name = args["kind"], args.get("which", "")
    which = name.strip()
    if kind == "file":
        if name != which:
            raise Pause("A file name for a watch can't start or end with whitespace.")
        if not which.startswith(("/", "~/")) or saved.path_problem(which):
            raise Pause("Give an absolute file name or one starting with ~/.")
        return {"path": os.path.expanduser(which), "title": Path(which).name}
    if kind == "session":
        # Thousands of records, and one may lie on a drive that hangs.
        t = local.bounded(("choose", word), lambda: choose(kind, which, sessions.sessions(), may), 20)
        sessions.prepare(t)
        return t
    if kind == "program":
        return choose(kind, which, local.programs(engine.world, which))
    t = choose(kind, which, windows.windows(engine))
    for key in windows.KEYS:
        words = args.get("says_" + key, [])
        if not isinstance(words, list) or len(words) > 6 or any(
                not isinstance(w, str) or not w.strip() or len(w) > 80 for w in words):
            raise Pause("Give up to six short phrases for each event.")
        t[key] = words
    t["initial"] = windows.matches(t, t.pop("full_title"))
    if not asked_for(which, t["title"]):
        # Found by its app or number: that is what it is called, then.
        t["title"] = "a window of " + saved.plain_label(t["class"])
    if any(t[k] for k in windows.KEYS):
        t["until"] = "Until the requested words appear or the window closes"
    return t


def cannot(world, item, m, pictures):
    kind, t = item["kind"], item["target"]
    why = {}
    if not world.which("notify-phone") or m.get("phoneMissing"):
        why["phone"] = "notify-phone isn't installed."
    if kind == "window":
        if not pictures:
            why["stuck"] = "This watch has no permission to check pictures."
        for k in windows.KEYS:
            if not t[k]:
                why[k] = "It was given no words to look for that would say so."
    elif t.get("program") == "codex":
        why["answer"] = "Codex doesn't show when it is waiting for an answer."
    elif kind in ("file", "program"):
        why["answer"] = "This watch can't tell when you are needed."
        if kind == "file" or m.get("noExit"):
            why["error"] = "This watch can't tell whether there was an error."
        if "unit" in t:
            why["stuck"] = "A service doesn't show a single process's processor time."
    m["cannot"] = [{"key": k, "why": v} for k, v in why.items()]


def quiet(values, now):
    if not values["quietOn"]:
        return False
    start, end = values["quiet"]
    at = time.strftime("%H:%M", time.localtime(now))
    return start <= at < end if start <= end else at >= start or at < end


def enabled(values, key):
    if key == "stopped":
        return values["finished"] or values["error"]
    return values[key]


def target_ended(kind, memory, phrase):
    return (kind == "program" or phrase == "the window closed"
            or kind == "session" and memory.get("over") is True)


def state(m, now, text, tone="active"):
    if m.get("state") != text:
        m["since"] = int(now)
    m.update(state=text, tone=tone)


def send(world, channel, key, text):
    if channel == "desktop":
        return announce.show(FIXED[key], run=world.run)
    if not world.which("notify-phone"):
        return "missing"
    try:
        # Longer than the script's own curl, or a slow send counts as failed
        # and the message arrives twice.
        done = world.run(["notify-phone"], input=text, text=True, timeout=30,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "failed" if done.returncode else ""
    except FileNotFoundError:
        return "missing"
    except (OSError, subprocess.SubprocessError):
        return "failed"


class Engine:
    def __init__(self, world):
        self.world = world
        self.flag = self.observed = False
        self.epoch = 0
        self.handles = local.Handles()
        self.due = {}
        self.lists = {}
        #: What is remembered of each agent's watches. The file is how it
        #: survives a restart; one that can't be written loses nothing now.
        self.memory = {}
        self.bad = set()
        self.beat = {}
        self.guard = threading.RLock()
        self.poll_guard = threading.Lock()
        self.seen_epoch = 0

    def set_locked(self, on):
        if on != self.flag:
            self.epoch += 1
        self.flag = on

    def unlocked(self):
        if self.flag:
            raise Locked
        answer = self.world.locked()
        if answer is not None:
            if self.observed != answer:
                self.epoch += 1
            self.observed = answer
        if self.flag or self.observed:
            raise Locked

    def add(self, agent_id, args, word):
        # Leave time for the saved-list lock and the tool reply.
        deadline = self.world.mono() + TOOL_WAIT_S - saved.LOCK_WAIT_S - 1
        try:
            got = saved.items(agent_id)
            if got.state != "ok":
                raise Pause("its list of watches can't be read")
            kind = args["kind"]
            cfg = runtime.Config()
            for last in (False, False, True):
                judge(cfg, agent_id, kind, word)
                chats = Chats(cfg, agent_id, first=not got.mark)
                try:
                    t = resolve(self, args, chats.may(word), word)
                except Pause:
                    judge(runtime.Config(), agent_id, kind, word)
                    # Said whatever was asked for, there or not: it tells nothing of a chat.
                    if kind == "session" and chats.full():
                        raise Pause(FULL) from None
                    raise
                try:
                    pictures, file_paths = judge(runtime.Config(), agent_id, kind, word, t,
                                                 first=not got.mark)
                    break
                except (Pause, sessions.Unknown):
                    # A chat shut in this very moment is looked for again, and is
                    # not there: the agent is not told that it was.
                    if kind != "session":
                        raise
                    if chats.full():
                        raise Pause(FULL) from None
                    if last:
                        raise ValueError from None
                    cfg = runtime.Config()
            if kind == "file":
                t["initial"] = local.bounded(("info", word, t["path"]),
                                             lambda: local.file_info(file_paths))
            if kind == "window" and pictures and any(t[k] for k in windows.KEYS):
                # Establish what was there before a first poll can miss a change.
                baseline = {"stableId": t["stableId"]}
                windows.picture(self, {"target": t}, baseline)
                t["initial"] += baseline["words"]
                t["baseline"] = baseline
            t.setdefault("until", UNTIL[kind])
            with self.guard:
                if kind == "program" and "pid" in t:
                    fd = self.handles.open(t)
                    if fd is None:
                        raise Pause("That program has already ended.")
                else:
                    fd = None
                if self.world.mono() >= deadline:
                    if fd is not None:
                        os.close(fd)
                    raise Pause("Checking that target took too long. Try again.")
                item, why = saved.add_item(agent_id, kind, t, word)
                if not item:
                    if fd is not None:
                        os.close(fd)
                    return False, why
                if fd is not None:
                    self.handles.live[item["id"]] = fd
            memory = {}
            cannot(self.world, item, memory, pictures)
            lines = [f"Watching {item['label']} ({item['id']}). {item['until']}."]
            if memory["cannot"]:
                lines.append("The watch is set. What it can't tell or do:")
            lines.extend(f"- {c['key']}: {c['why']}" for c in memory["cannot"])
            return True, "\n".join(lines)
        except Locked:
            return False, "The screen is locked."
        except Pause as e:
            return False, str(e)
        except Exception:
            return False, "Can't check that target now."

    def stop(self, agent_id, item_id, word):
        why = saved.stop_item(agent_id, item_id, word)
        return not why, why or "Stopped."

    def listing(self, agent_id, caller=callerword.PERSON):
        got = saved.items(agent_id)
        if got.state != "ok":
            return False, got.why
        rows, cfg = status(agent_id)["items"], runtime.Config()
        lines, chats = [], Chats(cfg, agent_id)
        cycle = {}
        for i in got.items:
            word = saved.item_caller(i)
            if caller != callerword.PERSON and (word is None or word != caller):
                continue
            r = rows.get(i["id"], {})
            tone = "paused" if r.get("state", "").startswith("paused") else r.get("tone", "unknown")
            shown = "-"
            if not chats.stuck or i["kind"] not in ("file", "session"):
                try:
                    judge(cfg, agent_id, i["kind"], word, i["target"], cycle, chats=chats)
                    shown = i["label"]
                except Exception:
                    pass
            lines.append(f"{i['id']} {shown} {i['kind']} {tone}")
        return True, "\n".join(lines) or "No watches."

    def act(self, does, agent_id, item_id):
        if does != "notify.test":
            return None
        try:
            item = next(i for i in saved.items(agent_id).items if i["id"] == item_id)
            results = []
            for c in ("desktop", "phone"):
                if item["values"][c]:
                    judge(runtime.Config(), agent_id, item["kind"],
                          saved.item_caller(item), item["target"])
                    results.append(send(self.world, c, "test", "Something needs you"))
            if results and not any(results):
                return True, "Test sent."
        except Exception:
            pass
        return False, "Couldn't send the test."

    def keep(self, agent, data, now):
        try:
            save(agent, data, now)
            return True
        except Exception:
            return False

    def note(self, agent, item, m, field, fixed):
        """Word that a watch is not watching, where it reports: once a channel,
        tried again until it went, and not in quiet hours."""
        values, sent = item["values"], m.get(field) or []
        if quiet(values, self.world.now()):
            return
        for channel in ("desktop", "phone"):
            if not values[channel] or channel in sent:
                continue
            if item not in saved.items(agent).items:
                break
            if channel == "desktop":
                why = announce.show(fixed, run=self.world.run)
            else:
                why = send(self.world, channel, "", "Something needs you")
            if not why:
                sent.append(channel)
        m[field] = sent

    def observe(self, item, m, pictures, cycle, file_paths):
        kind = item["kind"]
        if kind == "program":
            if "unit" in item["target"]:
                return local.service(self.world, item["target"])
            with self.guard:
                return self.handles.program(self.world, item, m, cycle)
        if kind == "session":
            return sessions.session(self.world, item, m)
        if kind == "file":
            copy = dict(m)
            event = local.bounded(("look", saved.item_caller(item), item["id"]),
                                  lambda: local.file(self.world, item, copy, cycle, file_paths))
            m.clear()
            m.update(copy)
            return event
        return windows.window(self, item, m, pictures)

    def deliver(self, agent, data, item, m):
        p, now = m["pending"], self.world.now()
        key, phrase = p["key"], p["phrase"]
        values = item["values"]
        if quiet(values, now):
            state(m, now, f"{phrase}; will tell you at {values['quiet'][1]}",
                  "idle" if key == "finished" else "problem")
            return
        if now < p.get("retry", 0):
            if p.get("failed"):
                state(m, now, p["failed"], "problem")
            return
        message = f"{item['label']}: {phrase}"
        self.keep(agent, data, now)
        failed = []
        for channel in ("desktop", "phone"):
            if not values[channel] or channel in p["sent"]:
                continue
            if item not in saved.items(agent).items:
                return
            word = saved.item_caller(item)
            pictures, _ = judge(runtime.Config(), agent, item["kind"], word, item["target"])
            if item["kind"] == "session":
                sessions.verify(item["target"], m)
            if item["kind"] == "window":
                self.unlocked()
                # A closed window leaves the observation valid. A reused ID raises.
                if key != "stopped":
                    windows.locate(self, item["target"], m)
                if p.get("picture") and not pictures:
                    raise Pause("window pictures are no longer allowed")
            if item not in saved.items(agent).items:
                return
            if item["kind"] in ("session", "window"):
                # The identity check can take time.
                why = crew_links.watch_refusal(word, agent, runtime.Config())
                if why:
                    raise Pause(saved.plain_label(why))
            result = send(self.world, channel, key,
                          message if values["phoneText"] == "what" else "Something needs you")
            if not result:
                p["sent"].append(channel)
                if key in ("answer", "stuck") and not p.get("recorded") \
                        and any(i["id"] == item["id"] for i in saved.items(agent).items):
                    p["recorded"] = appactivity.record(agent, message, [phrase], item["by"], "done",
                                                       watching=True)
                self.keep(agent, data, now)
            elif channel == "phone" and result == "missing":
                m["phoneMissing"] = True
                cannot(self.world, item, m, pictures)
                if not p["sent"]:
                    failed.append("phone")
            else:
                failed.append("phone" if channel == "phone" else "computer")
        if failed:
            delay = min(600, p.get("delay", 5) * 2)
            p.update(delay=delay, retry=now + delay)
            p["failed"] = "couldn't reach your " + " or ".join(failed)
            state(m, now, p["failed"], "problem")
            return
        if key in ("finished", "stopped", "error") and p["sent"]:
            if saved.stop_item(agent, item["id"]):
                return
            how = {"finished": "done", "error": "failed"}.get(key, "stopped")
            next_at = m.get("next", 0)
            m.clear()
            m["next"] = next_at
            appactivity.record(agent, message, [phrase], item["by"], how, watching=True)
            return
        del m["pending"]
        state(m, now, phrase, "idle" if key == "finished" else "problem")

    def check(self, agent, data, item, cycle, due):
        m = data["items"].setdefault(item["id"], {})
        now, kind = self.world.now(), item["kind"]
        if self.world.which("notify-phone"):
            m.pop("phoneMissing", None)
        try:
            if "cfg" not in cycle:
                cycle["cfg"] = runtime.Config()
            pictures, file_paths = judge(cycle["cfg"], agent, kind, saved.item_caller(item),
                                         item["target"], cycle)
            if kind == "window":
                self.unlocked()
                was_locked = m.pop("locked", False)
                if m.get("epoch") != self.epoch or was_locked:
                    m.pop("changed", None)
                    m["epoch"] = self.epoch
            cannot(self.world, item, m, pictures)
            pending = m.get("pending")
            if pending and not enabled(item["values"], pending["key"]):
                del m["pending"]
                if m.get("final") and not target_ended(kind, m, pending["phrase"]):
                    m["final"] = False
            if due and not m.get("final"):
                event = self.observe(item, m, pictures, cycle, file_paths)
                cannot(self.world, item, m, pictures)
                pending = m.get("pending")
                answer_waiting = False
                if kind == "window" and pending and pending["key"] == "answer":
                    seen = m["seen"]
                    answer_waiting = (bool(set(pending["words"]).intersection(seen))
                                      if "words" in pending
                                      else any(word.startswith("answer") for word in seen))
                    if not answer_waiting:
                        del m["pending"]
                        m.pop("episode", None)
                    elif event and (event[0] == "stuck" or (
                            not enabled(item["values"], event[0]) and
                            not target_ended(kind, m, event[1]))):
                        event = None
                if event:
                    key, phrase = event
                    state(m, now, phrase, "idle" if key == "finished" else "problem")
                    # An ending the person switched off is not the end of what
                    # they asked about, unless the target is gone for good.
                    m["final"] = key not in ("answer", "stuck") and (
                        enabled(item["values"], key) or target_ended(kind, m, phrase))
                    m["event"], m["said"] = key, phrase
                    # The kind of news is part of it: a window says "finished"
                    # and "error" in the same words.
                    episode = key if key == "stuck" else f"{key} {phrase}"
                    if key == "answer":
                        question = m["answerWords"] if kind == "window" else m.get("asked")
                        episode = f"{episode} {question}"
                    if m.get("episode") != episode:
                        m.pop("pending", None)
                    if m.get("episode") != episode and enabled(item["values"], key):
                        m["pending"] = dict(key=key, phrase=phrase, sent=[],
                                            picture=kind == "window" and pictures and key != "stopped")
                        if kind == "window" and key == "answer":
                            m["pending"]["words"] = m["answerWords"]
                    m["episode"] = episode
                elif not answer_waiting:
                    m.pop("episode", None)
                    # A question already answered or a stall that cleared
                    # during quiet hours no longer needs the person.
                    if kind != "window" or m.get("event") == "stuck":
                        m.pop("pending", None)
                    state(m, now, "watching")
            if "pending" in m:
                self.deliver(agent, data, item, m)
            elif m.get("final"):
                state(m, now, m["said"], "idle" if m["event"] == "finished" else "problem")
            m.pop("paused", None)
            m.pop("lost", None)
            m.pop("lost_told", None)
        except Locked:
            m["locked"] = True
            state(m, now, "paused while the screen is locked", "idle")
        except Pause as e:
            if str(e) != "not approved":
                self.note(agent, item, m, "paused", PAUSED)
            state(m, now, "paused: " + saved.plain_label(e), "problem")
        except Exception as e:
            m.pop("hold", None)
            m.pop("changed", None)
            m.pop("free", None)
            state(m, now, UNKNOWN if isinstance(e, sessions.Unknown) else "can't tell right now", "problem")
            if now - m.setdefault("lost", int(now)) >= LOST_S:
                self.note(agent, item, m, "lost_told", LOST)

    def poll(self):
        with self.poll_guard:
            self._poll()

    def _poll(self):
        with self.guard:
            before = set(self.handles.live)
        cycle, active, agents = {}, set(), set()
        now = self.world.mono()
        lock_changed = self.seen_epoch != self.epoch
        self.seen_epoch = self.epoch
        for folder in saved.root().glob("*"):
            agent = folder.name
            if not saved._ID.fullmatch(agent):
                continue
            agents.add(agent)
            try:
                s = (folder / "watches.json").lstat()
                stamp = (s.st_ino, s.st_size, s.st_ctime_ns, folder.lstat().st_mode)
            except FileNotFoundError:
                continue
            except OSError:
                stamp = None
            if not stamp or agent in self.bad or self.lists.get(agent, (None,))[0] != stamp:
                previous = self.lists.get(agent)
                got = saved.items(agent)
                if previous and previous[1].mark != got.mark:
                    old = {i["id"]: i["rev"] for i in previous[1].items}
                    for i in got.items:
                        if old.get(i["id"]) != i["rev"]:
                            self.due.pop(i["id"], None)
                self.lists[agent] = stamp, got
            got = self.lists[agent][1]
            if got.state != "ok":
                if agent not in self.bad and not announce.show(UNREADABLE, run=self.world.run):
                    self.bad.add(agent)
                continue
            self.bad.discard(agent)
            ids = {i["id"] for i in got.items}
            active.update(ids)
            todo = [i for i in got.items if now >= self.due.get(i["id"], 0)
                    or lock_changed and i["kind"] == "window"]
            if not ids or not todo and now < self.beat.get(agent, 0):
                continue
            if agent not in self.memory:
                self.memory[agent] = load(agent)
            data = self.memory[agent]
            restorable = {s["item"]["id"] for s in got.stopped if saved._age(s["at"]) <= saved.RESTORE_S}
            data["items"] = {k: v for k, v in data["items"].items() if k in ids or k in restorable}
            # Window captures take seconds: everything else first.
            for item in sorted(todo, key=lambda i: i["kind"] == "window"):
                key = item["id"]
                m = data["items"].get(key, {})
                due = (key not in self.due or now >= m.get("next", 0)
                       or lock_changed and item["kind"] == "window")
                pending = m.get("pending")
                if not due and pending and pending["key"] in ("answer", "stuck"):
                    wall = self.world.now()
                    due = (wall >= pending.get("retry", 0) and not quiet(item["values"], wall)
                           and enabled(item["values"], pending["key"]))
                self.check(agent, data, item, cycle, due)
                m = data["items"][key]
                if due:
                    m["next"] = now + EVERY[item["values"]["every"]]
                self.due[key] = m["next"]
                if "pending" in m:
                    # Quiet hours end on a minute boundary. Don't rewrite the
                    # memory each second for a whole night.
                    wall = self.world.now()
                    if quiet(item["values"], wall):
                        self.due[key] = min(m["next"], now + 60 - wall % 60)
                    elif m["pending"].get("retry", 0) > wall:
                        self.due[key] = min(m["next"], now + m["pending"]["retry"] - wall)
            self.beat[agent] = now + 90 if self.keep(agent, data, self.world.now()) else now
        with self.guard:
            # Watches added during this poll might not have been read yet.
            self.handles.keep(active | (self.handles.live.keys() - before))
        self.due = {k: v for k, v in self.due.items() if k in active}
        self.lists = {k: v for k, v in self.lists.items() if k in agents}


class Service:
    status = staticmethod(status)

    def __init__(self):
        self.engine = Engine(World())
        self.worker = None
        self.wake = threading.Event()
        self.ending = False

    def start(self, daemon):
        self.engine.set_locked(getattr(daemon, "locked", False))
        self.ending = False
        self.worker = threading.Thread(target=self.work, daemon=True, name="watches")
        self.worker.start()

    def work(self):
        while self.wake.wait():
            self.wake.clear()
            if self.ending:
                with self.engine.guard:
                    self.engine.handles.keep(set())
                return
            try:
                self.engine.poll()
            except Exception as e:
                appservices._say(f"watch poll failed ({type(e).__name__})")

    def poll(self, now):
        self.wake.set()

    def locked(self, on):
        self.engine.set_locked(on)
        self.wake.set()

    def changed(self, agent_id):
        self.wake.set()

    def act(self, *args):
        return self.engine.act(*args)

    def stop(self):
        self.ending = True
        self.engine.set_locked(True)
        self.wake.set()
        if self.worker:
            self.worker.join(timeout=1)


service = Service()
appservices.register(service)


def tool(name, description, props, required):
    def handle(call, args):
        engine = service.engine
        person = call.caller == callerword.PERSON
        if name == "watch_add":
            return engine.add(call.agent, args, call.caller)
        if name == "watch_stop":
            if callerword.parse(call.caller) is None:
                return False, "there is no such watch"
            return engine.stop(call.agent, args["id"], None if person else call.caller)
        return engine.listing(call.agent, call.caller)

    schema = dict(type="object", properties=props, required=required, additionalProperties=False)
    apptools.register(name, lambda spec, word: True,
                      dict(description=description, inputSchema=schema), handle)


tool("watch_add", "Watch one target and notify the person. Returns its watch ID, end condition "
     "and limitations. Use says_* only for windows.",
     {"kind": {"type": "string", "enum": list(UNTIL),
               "description": "Choose the type of target to watch."},
      "which": {"type": "string", "description":
                "Session: Claude or Codex ID or part of its title. Program: PID, process name "
                "or user unit ending in .service. Window: stable ID, address or part of its title "
                "or class. Leave empty to list the sessions or programs there are. File: supply an absolute "
                "path or ~/path to the final file."},
      **{"says_" + k: {"type": "array", "maxItems": 6,
                       "description": f"Window only. Give up to six phrases indicating {meaning}. "
                                      "Leave out slashes, $ and a leading dot or ~: a phrase with one is refused as a "
                                      "path (for 'Go on? (y/n)' give 'Go on?'). Any newly appearing phrase in the title or permitted picture "
                                      "triggers the alert.",
                       "items": {"type": "string", "maxLength": 80}}
         for k, meaning in {"error": "an error", "finished": "completion",
                            "answer": "a request for input"}.items()}},
     ["kind"])
tool("watch_list", "List this agent's watches with their IDs, labels, kinds and states. "
     "Use the ID with watch_stop.", {}, [])
tool("watch_stop", "Stop one watch without affecting the target.",
     {"id": {"type": "string", "description": "Watch ID returned by watch_add or watch_list."}},
     ["id"])
