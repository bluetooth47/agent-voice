"""What `agentvoice app list --json` says of an application agent beyond what
format 1 had: its settings, its choices, what holds it to its rules and whether
it would start (the app agents v2 contract, section 8). The shape is frozen in
tests/fixtures/app-agents/v2/report.json.

Reads only. What only the person may see (their choices, their watches, what
the agents did, the shared list) is left empty unless `page`: any agent may
run the plain listing; the permission hook guards the other.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

import appagents
import appsettings
import hold


# --- the shared "never touch" list -----------------------------------------------------

def never_touch(cfg) -> tuple[list[str], str]:
    """(`neverTouch` from the settings, why it cannot be used). A list that
    cannot be read whole is no list: whoever holds an agent to it refuses."""
    return cfg.never_touch()


def shared(cfg, page: bool) -> dict:
    got, why = never_touch(cfg)
    if why and not page:
        why = "it can't be used; the Communal page says why"
    return {"neverTouch": got if page else [], "state": "unreadable" if why else "ok", "why": why}


# --- what a menu offers ------------------------------------------------------------------

def _ago(at) -> str:
    days = int((time.time() - at) // 86400) if isinstance(at, (int, float)) and at else -1
    if days < 0:
        return ""
    if days < 2:
        return "changed " + ("today", "yesterday")[days]
    if days < 14:
        return f"changed {days} days ago"
    return f"changed {days // 7} weeks ago" if days < 60 else f"changed {days // 30} months ago"


NOTES_WAIT_S = 2.0


def notes_now(wait_s: float = NOTES_WAIT_S) -> list[dict]:
    """The communal notes, each by `name@made`: one note, not one name. Waits
    for the notes' own lock no longer than `wait_s`, then raises."""
    import notes
    with notes._locked_within(wait_s):
        view = notes._Home("communal")
        rows = [notes._entry_out(name, (meta or {}).get(name), meta is None)
                | {"made": ((meta or {}).get(name) or {}).get("made", 0)}
                for _, meta, got in view.parts.values() for name in got]
    out = {}
    for n in sorted(rows, key=lambda n: n["name"]):
        made = n["made"] if type(n["made"]) is int and n["made"] >= 0 else 0
        note = _ago(n["at"])
        out.setdefault(f"{n['name']}@{made}", {"id": f"{n['name']}@{made}", "label": n["name"],
                                               **({"note": note} if note else {})})
    return list(out.values())


def note_source() -> list[dict]:
    try:
        return notes_now()
    except Exception:  # noqa: BLE001 -- busy, or not to be read: none to tick now
        return []


def place_source(cfg) -> list[dict]:
    """Who else may read a new note: nobody, the main agent, a voice agent."""
    out = [{"id": "communal", "label": "Communal"}]
    try:
        everyone = [("main", cfg.main_label())] + [(a["id"], a["label"]) for a in cfg.agents()]
    except Exception:  # noqa: BLE001
        return out
    return out + [{"id": i, "label": appsettings.plain_label(
        f"{name}{'’' if name.endswith('s') else '’s'} notes")} for i, name in everyone]


def monitor_source() -> list[dict]:
    out = [{"id": "main", "label": "Main screen"}]
    try:
        done = subprocess.run(["hyprctl", "monitors", "-j"], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=2, check=True)
        for m in json.loads(done.stdout)[:16]:
            if appsettings._MONITOR.fullmatch(m["name"]) and m["name"] != "main":
                out.append({"id": m["name"], "label": appsettings.plain_label(
                    f"{m['name']} ({int(m['width'])} × {int(m['height'])})")})
    except Exception:  # noqa: BLE001 -- no compositor to ask
        pass
    return out


_PICTURES = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff",
             ".webp": b"RIFF"}
PICTURE_MAX = 10 * 1024 * 1024


def _saved_at(mtime: float) -> str:
    """When the file was saved, so that one drawn over the same name reads
    as another: never how long ago, which changes by itself."""
    then = time.localtime(mtime)
    today = then[:3] == time.localtime()[:3]
    return time.strftime("saved %H:%M:%S" if today else "saved %Y-%m-%d %H:%M:%S", then)


def picture_source(folder) -> list[dict]:
    """The newest picture directly in the save folder: a plain file with one
    name, really a PNG, JPEG or WebP, at most 10 MiB. Never an SVG, which can
    hold code."""
    found = []
    try:
        fd = os.open(os.path.expanduser(folder), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except (OSError, TypeError):
        return []
    try:
        where = os.readlink(f"/proc/self/fd/{fd}")
        with os.scandir(fd) as it:
            for i, e in enumerate(it):
                if i >= 5000:
                    break
                if os.path.splitext(e.name)[1].lower() in _PICTURES:
                    try:
                        st = os.stat(e.name, dir_fd=fd, follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and 0 < st.st_size <= PICTURE_MAX:
                        found.append((st.st_mtime, e.name))
        for mtime, name in sorted(found, reverse=True)[:8]:
            try:
                f = os.open(name, appagents._O_FILE, dir_fd=fd)
                try:
                    head = os.read(f, 12)
                finally:
                    os.close(f)
            except OSError:
                continue
            ext = os.path.splitext(name)[1].lower()
            if head.startswith(_PICTURES[ext]) and (ext != ".webp" or head[8:12] == b"WEBP"):
                return [{"id": os.path.join(where, name), "label": appsettings.plain_label(name),
                         "note": _saved_at(mtime)}]
    except OSError:
        pass
    finally:
        os.close(fd)
    return []


# --- the program's version ----------------------------------------------------------------

#: How long an answer is kept that the file it came from does not settle: a
#: script stays the same when what it starts is updated, and a program that
#: did not answer may do so later.
VERSION_KEEP_S = 60
VERSION_WAIT_S = 5


def claude_version() -> str:
    """The version of the `claude` that would run, "" when it can't be told.
    Its own installer keeps each version as a file of that name; a program is
    asked once, and a script (Omarchy's account switch is one) or one that
    gave no answer again after VERSION_KEEP_S. Omarchy's first-use installer is
    never run: that would install Claude Code."""
    from adapters.base import installed
    exe = shutil.which("claude")
    if not exe or not installed("claude"):
        return ""
    real = os.path.realpath(exe)
    if re.fullmatch(r"\d+\.\d+\.\d+", os.path.basename(real)):
        return os.path.basename(real)
    from paths import RUNTIME_DIR
    try:
        st = os.stat(real)
        with open(real, "rb") as f:
            script = f.read(2) == b"#!"
        mark = [real, st.st_ino, st.st_size, st.st_mtime_ns]
        keep = Path(RUNTIME_DIR) / "claude-version.json"
        try:
            got = json.loads(keep.read_text())
            if got["mark"] == mark and isinstance(got["version"], str) and (
                    (got["version"] and not script)
                    or 0 <= time.time() - got["at"] < VERSION_KEEP_S):
                return got["version"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        version = _asked_version(exe)
        keep.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = keep.with_name(f".claude-version.{os.getpid()}")
        tmp.write_text(json.dumps({"mark": mark, "version": version, "at": time.time()}))
        os.replace(tmp, keep)
        return version
    except OSError:
        return ""


def _asked_version(exe: str) -> str:
    from adapters.base import stop_tree

    try:
        with subprocess.Popen([exe, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True, env={
                                  **os.environ, "DISABLE_AUTOUPDATER": "1",
                                  "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}) as probe:
            try:
                stdout, _ = probe.communicate(timeout=VERSION_WAIT_S)
            except subprocess.TimeoutExpired:
                stop_tree(probe)
                return ""
            if probe.returncode != 0:
                return ""
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.match(r"(\d+\.\d+\.\d+)\b", stdout.decode("utf-8", "replace"))
    return m.group(1) if m else ""


def _of_adapter(program: str, name: str, failed: str) -> str:
    """What the program's own adapter says by `name`; "" when it has no such
    thing to say, `failed` when it can't be had."""
    try:
        import adapters
        say = getattr(adapters.REGISTRY.get(program), name, None)
        said = "" if say is None else say()
        return said if isinstance(said, str) else failed
    except Exception:  # noqa: BLE001 -- not known is never "no problem"
        return failed


def version_problem(program: str) -> str:
    """Why no application agent can be held on this program here now: another
    version than its guard was tested on, or (Antigravity) no closed box."""
    if program != "claude":
        return _of_adapter(program, "app_problem", "whether it can be held here can't be told")
    from adapters.claude_code import ClaudeCode
    got = claude_version()
    if got and got == ClaudeCode.APP_RECORDED_CLI:
        return ""
    return (f"Claude Code is {got or 'a version that can’t be told'}, and its rules were tested "
            f"on {ClaudeCode.APP_RECORDED_CLI}")


# --- one row ------------------------------------------------------------------------------

class Reporter:
    """One report's worth of answers, each worked out at most once."""

    def __init__(self, cfg, page: bool) -> None:
        self.cfg, self.page = cfg, page
        self._kept: dict = {}

    def _once(self, name: str, fn):
        if name not in self._kept:
            self._kept[name] = fn()
        return self._kept[name]

    def row(self, agent, entry, state: str, why: str, backend: dict, start_why: str,
            saved=None, judged=None) -> dict:
        """The new keys of one agent's row. `why` is why it is not approved,
        `start_why` anything else that would stop it for the person. `entry`
        is its approval as far as it counts, `saved` as it is saved and
        `judged` what hold.judge said of that."""
        import held_report
        if judged is not None and not judged.ok:
            start_why = start_why or why
        m = agent.manifest if agent.manifest is not None else agent.told
        two = m is not None and appagents.format_of(m) == appagents.FORMAT_2
        text = m or {}
        page = agent.page if agent.ok else None
        choices = appsettings.read(agent.id, page, (agent.parts or {}).get("settings", ""))
        # As `start` reads them: every entry of its id, one given twice included.
        fresh = choices.state == "missing" and not appsettings.had_choices(
            appsettings.entries_for(self.cfg, agent.id))
        if fresh:
            choices.why = "it has no saved choices yet"
        # A held agent runs nowhere, so nothing holds it to a rule now either.
        rules = self._rules(page, "held" if judged is not None and not judged.ok else state, why,
                            choices, backend)
        # With no rule of its own too: the launch refuses it on a version its
        # guard was not tested on, or where no closed box can be made.
        problem = self._problem(backend["program"]) if state != "refused" else ""
        ready = self._ready(state, why, choices, backend, start_why
                            or next((r["why"] for r in rules if r["why"]), "") or problem)
        held = self._held(state, rules, backend, ready, problem)
        out = {
            "format": 2 if two else 1,
            "about": text.get("about", text.get("job", "")),
            "say": text.get("say", ""),
            "short": text.get("short", text.get("job", "")),
            "mayAsk": list(text.get("asks", [])),
            "approvedRules": _approved_rules(entry),
            "settings": None if page is None else {
                "file": m["settings"], "page": json.loads(json.dumps(page)), "rules": rules,
                "warnings": list(agent.warnings)},
            "choices": {"state": choices.state, "why": choices.why, "rev": choices.rev,
                        "values": choices.values if self.page else {},
                        "misfit": choices.misfit if self.page else
                        [{"key": x["key"], "why": "it no longer fits"} for x in choices.misfit]},
            "askAnyway": self._ask_anyway(agent, saved, entry, choices, backend, state),
            "hold": held_report.row(agent, saved, choices, judged, self.page),
            "items": None, "limits": _limits(m, two, state, backend), "status": {}, "sources": {}, "last": [], "held": held, "ready": ready}
        if self.page and state in ("changed", "unapproved"):
            preview, defaults = appsettings.choice_preview(agent, choices)
            if state == "changed" and preview is not None:
                out["choicePreview"] = preview
            if defaults:
                out["choiceDefaults"] = defaults
        if self.page and page is not None:
            services = {}
            if any(p["part"] in ("status", "job-list") for p in appsettings.parts_of(page)):
                import appservices
                services = appservices.status(agent.id)
            out["items"] = self._items(agent.id, page, services, state)
            out["status"] = _status(page, services)
            out["sources"] = self._sources(page, choices)
        if self.page and state != "refused":
            import appactivity
            out["last"] = appactivity.read(agent.id)
        return out

    def _ask_anyway(self, agent, saved, entry, choices, backend, state) -> dict | None:
        """The digest is what turns it on, so only the page is given it. `open`:
        whether such a switch opens anything yet (crew_links.ANYWAY_OPEN, the
        person's to decide); while it does not, none is on."""
        if state == "refused" or not backend["focused"]:
            return None
        # A new yes uses the grants the page will write. An existing yes is
        # judged against the saved entry, as crew_links.anyway does.
        on, digest, why, _ = appagents.ask_anyway(agent, saved, choices)
        if self.page and entry != saved and not on:
            _, digest, _, _ = appagents.ask_anyway(agent, entry, choices)
        import crew_links
        opened = getattr(crew_links, "ANYWAY_OPEN", False) is True
        return {"on": on and opened, "digest": digest if self.page else "", "why": why,
                "open": opened}

    @staticmethod
    def _ready(state, why, choices, backend, start_why) -> dict:
        ours = {"unreadable": f"its saved choices can't be read ({choices.why})"}.get(
            choices.state, choices.why)
        # Held comes first: it has an approval, and nothing else is worth
        # saying until the person has looked at it.
        first = why if state in ("refused", "unapproved") or why == hold.WAITING else ""
        first = first or ours or (why if state != "approved" else "") \
            or (backend["why"] if not backend["ok"] else "") or start_why
        if state != "approved" and not first:
            first = "it is not approved"
        return {"ok": not first, "why": first}

    def _rules(self, page, state, why, choices, backend) -> list[dict]:
        out = []
        for rule, part in appsettings.rule_parts(page).items():
            program = backend["program"]
            answer = appagents.rule_answer(program, rule)
            not_held = {"ok": "", "unreadable": "its saved choices can't be read"}.get(
                choices.state, choices.why)
            if not not_held and state != "approved":
                not_held = why or "you have not approved it"
            if not not_held and answer != appagents.ENFORCED:
                not_held = answer[len(appagents.REFUSED):].strip()
            if not not_held and not backend["ok"]:
                not_held = backend["why"] or "its program cannot run it"
            if not not_held:
                not_held = self._problem(program)
            out.append({"key": part["key"], "rule": rule, "label": part["label"],
                        "held": "no" if not_held else "enforced", "why": not_held})
        return out

    def _problem(self, program: str) -> str:
        return self._once(f"version {program}", lambda: version_problem(program))

    def _held(self, state, rules, backend, ready, problem="") -> dict:
        program = backend["program"]
        shared_held = "enforced" if state != "refused" and not problem and appagents.rule_answer(
            program, "paths.never") == appagents.ENFORCED else "told"
        if state == "refused":
            got, why = "no", "it is refused"
        elif any(r["held"] != "enforced" for r in rules):
            got, why = "no", next((r["why"] for r in rules if r["why"]), "")
        elif backend["focused"] and problem:
            got, why = "no", problem
        elif backend["focused"] and backend["ok"]:
            said = appagents.PROGRAM_SAID.get(program, program)
            got, why = "told", (
                f"{said}'s closed box holds it to its folders; the rest it is told"
                if shared_held == "enforced" else
                f"{said} is told its rules; nothing holds it to them")
        else:
            got, why = "enforced", ""
        # One not approved yet still says what it would be told; one that is, and
        # can't start, is held to nothing.
        if not ready["ok"] and (got == "enforced" or (got == "told" and state == "approved")):
            got, why = "no", ready["why"]
        # The adapter's own words, for the person to read before approving.
        unread = "What this program can't be held to can't be read now."
        said = {key: "" if state == "refused" or (key == "line" and not ready["ok"])
                else self._once(f"{name} {program}", lambda n=name, f=failed: _of_adapter(program, n, f))
                for key, name, failed in (("line", "app_line", ""), ("brief", "app_brief", unread),
                                          ("disclosure", "app_disclosure", unread))}
        return {"state": got, "why": why, "shared": shared_held, **said}

    def _items(self, agent_id, page, services, state) -> dict | None:
        job = appsettings.does_part(page, "watch.list")
        if job is None:
            return None
        got = appsettings.items(agent_id)
        live = services.get("items", {})
        rows = []
        for i in got.items:
            s = live.get(i["id"]) if isinstance(live.get(i["id"]), dict) else {}
            tone = s.get("tone") if s.get("tone") in ("active", "idle", "problem") else "problem"
            cannot = [{"key": c["key"], "why": appsettings.plain_label(c["why"])}
                      for c in s.get("cannot") or () if isinstance(c, dict)
                      and c.get("key") in appsettings.WATCH_KEYS and isinstance(c.get("why"), str)]
            off = {c["key"] for c in cannot}
            since = s.get("since")
            rows.append({
                "id": i["id"], "rev": i["rev"], "label": appsettings.plain_label(i["label"]),
                "kind": i["kind"], "until": appsettings.plain_label(i["until"]),
                "state": appsettings.plain_label(s.get("state") or "not being watched now"),
                "tone": tone, "since": since if type(since) is int else _began(i["at"]), "by": i["by"],
                "where": [k for k in ("desktop", "phone") if i["values"][k] is True and k not in off],
                "values": i["values"], "cannot": cannot})
        return {job["key"]: {"state": got.state, "why": got.why, "list": rows}}

    def _sources(self, page, choices) -> dict:
        out = {}
        for part in appsettings.parts_of(page):
            kind = part.get("from") or part["part"]
            if kind == "monitors":
                out[part["key"]] = self._once("monitors", monitor_source)
            elif kind == "note-places":
                out[part["key"]] = self._once("places", lambda: place_source(self.cfg))
            elif kind == "note-list":
                out[part["key"]] = self._once("notes", note_source)
            elif part["part"] == "picture":
                folder = choices.rules.get("paths.write")
                out[part["key"]] = picture_source(folder) if folder else []
        return out


def _began(at: str) -> int:
    age = appsettings._age(at)
    return int(time.time() - age) if age < 1e10 else 0


#: What an agent that opens files but has no index is not able to do on Claude
#: Code, where the search tools are kept from it (the contract, section 4).
NO_LOOKING = "Here it opens files you point it at. It doesn't look round folders."


def _limits(m, two: bool, state: str, backend: dict) -> list[str]:
    """What it can't do on the program it runs on, in plain lines."""
    if not two or state == "refused" or backend["program"] != "claude":
        return []
    return [NO_LOOKING] if "read" in m["tools"] and "index" not in m["tools"] else []


def _status(page, services) -> dict:
    out = {}
    for part in appsettings.parts_of(page):
        if part["part"] == "status":
            s = services.get(part["does"])
            s = s if isinstance(s, dict) else {"problem": "This Agent Voice has no file index yet."}
            out[part["key"]] = {"label": appsettings.plain_label(s.get("label") or ""),
                                "text": appsettings.plain_label(s.get("text") or "", 300),
                                "busy": s.get("busy") is True,
                                "problem": appsettings.plain_label(s.get("problem") or "", 300)}
    return out


def _approved_rules(entry) -> list[dict]:
    raw = entry.get("rules") if isinstance(entry, dict) else None
    return [{"key": r["key"], "rule": r["rule"], "label": appsettings.plain_label(r["label"])}
            for r in raw[:len(appagents.SETTING_RULES)] if isinstance(r, dict)
            and all(isinstance(r.get(k), str) for k in ("key", "rule", "label"))
            and r["rule"] in appagents.SETTING_RULES and appsettings._KEY.fullmatch(r["key"])
            ] if isinstance(raw, list) else []
