"""Focused application agents: held to their folders, told the rest.

A program whose support table answers "focused: <what stands in for it>"
(Antigravity, adapters/antigravity.py) runs an application agent for the
person only, at Ask only, and only in a closed box (agy_sandbox.py). The box is
the lock on files. This module is what goes with it:

- `LINE`, `BRIEF`, `DISCLOSURE`: what the box cannot stop, in the words the person reads before
  approving and wherever the page says what is held;
- `brief(spec, skills, cwd)`: the approved manifest as standing instructions;
- `Did`: what the program's own stream says a turn did, kept per agent
  (`record`, `read`) and drawn on its card. After the fact, and only what the
  program reports: a sub-agent of its own is one line, its steps unseen
  (seen on agy 1.6.2, 2026-12-22).
  A help to the person and never evidence for a decision.

What holds on any program is the daemon's: the approval, who may reach it, the
lock, the stop, no launch extras.
"""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import time
import tomllib
from pathlib import Path

import paths

#: What each manifest tool is called in the brief. A tool not here is one
#: Agent Voice hands over itself (desktop, browser, mcp:), which it does only
#: on Claude Code: appagents refuses such a manifest on a focused program.
TOOL_WORDS = {"web": "searching the web and reading web pages",
              "read": "reading and searching files",
              "edit": "writing files",
              "shell": "running commands"}

SECRETS = ("Never open, list, search or quote secrets, and never the folders they are in: .env "
           "files, private keys, passwords and password stores, sign-in and token files, "
           "browser profiles, wallets, and Agent Voice's own folders.")

#: Shown whole before approving, and never called enforced. Each sentence is
#: something a recorded turn or a test showed (tests/fixtures/app-agents/
#: antigravity/box/, bench/app-agents/test_agy_box_real.py). Another wording of what the
#: person accepts is the person's to agree to.
DISCLOSURE = (
    "Antigravity runs in a closed box. It can read and change only its own scratch folder, "
    "which is emptied after each answer, and the folders you let it use. It does not ask you "
    "before doing that.\n\n"
    "The box cannot stop two things. The agent can read your Antigravity Google sign-in. And "
    "it is connected to Google, so anything it can read could be sent out through Google. "
    # The person's sentence, word for word (2026-12-28, when they let agents ask).
    "If something turns the agent against you in two chats, it can pass what it knows from one "
    "to the other through Google, or between two agents running at once.\n\n"
    "Which tools it uses is checked by Antigravity itself. If that check does not load, it may "
    "run commands, still inside the box.")

#: The top line, in place of "Its rules are enforced", and the one short line
#: for its card and the Crew map, which opens DISCLOSURE (the person's words).
LINE = "Held to its folders only"
BRIEF = "It can read your Google sign-in, and what it reads could be sent out through Google."

ITEMS_MAX = 40          # kept per agent
WHAT_MAX = 200          # characters of what each touched
TURN_MAX = 200          # calls followed in one turn
FILE_MAX = 64 * 1024
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def tool_words(tool: str) -> str:
    if tool.startswith("cli:"):
        return f"running the command {tool[4:]}"
    return TOOL_WORDS.get(tool, "")


def desktop_theme(spec: dict) -> str:
    """The current palette, only for an app agent that chose `theme`."""
    import appsettings

    settings = spec.get("settings") or {}
    values = settings.get("values") or {}
    if settings.get("why") or not any(
        p["part"] in ("choice", "menu") and values.get(p["key"]) == "theme"
        for p in appsettings.parts_of(spec.get("page"))
    ):
        return ""
    failure = "The desktop colours could not be read. Say so in your answer and draw Clean."
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    path = state / "omarchy/current/theme/colors.toml"
    limit = 64 * 1024
    try:
        # Check the opened file and refuse a symlink at the final component.
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                return failure
            with os.fdopen(fd, "rb", closefd=False) as file:
                data = file.read(limit + 1)
        finally:
            os.close(fd)
        if len(data) > limit:
            return failure
        theme = tomllib.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return failure

    names = {
        "background": "background", "foreground": "text", "accent": "accent",
        "selection": "selection", "muted": "muted", "splash_accent": "splash_accent",
        "splash_foreground": "splash_text", "dark_background": "dark_background",
        "darker_background": "darker_background", "lighter_background": "lighter_background",
        "dark_foreground": "dark_text", "light_foreground": "light_text",
        "bright_foreground": "bright_text", "red": "red", "yellow": "yellow",
        "orange": "orange", "green": "green", "cyan": "cyan", "blue": "blue",
        "magenta": "magenta", "brown": "brown", "bright_red": "bright_red",
        "bright_yellow": "bright_yellow", "bright_green": "bright_green",
        "bright_cyan": "bright_cyan", "bright_blue": "bright_blue",
        "bright_magenta": "bright_magenta", "icon_mark": "icon_mark",
        "active_border_color": "active_border", "active_tab_background": "active_tab_background",
        "hyprland_active_border": "hyprland_active_border",
        "hyprland_inactive_border": "hyprland_inactive_border",
    }
    colours = {}
    for key, name in names.items():
        value = theme.get(key)
        if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            colours[name] = value
    if "background" not in colours or "text" not in colours:
        return failure
    return "Desktop colours from Agent Voice:\n" + "\n".join(
        f"- {name}: {value}" for name, value in colours.items())


def brief(spec: dict, skills=(), cwd: str = "", home=None) -> str:
    """The approved manifest (`spec`, runtime._app_spec_from) as the agent's
    brief. `skills`: (name, folder) of each skill it names, read and hashed
    by this launch's check."""
    from adapters.base import where_path
    home = str(home or Path.home()).rstrip("/")
    tools = [t for t in spec.get("appTools") or () if isinstance(t, str)]
    words = [w for w in map(tool_words, tools) if w]
    out = [f"You are {spec.get('label') or spec.get('id')}, an agent with one job: "
           f"{spec.get('job', '')}",
           "Keep to that job. If you are asked for anything else, say in one line that it is not "
           "your job, and stop.",
           "Use only what the job needs: " + ("; ".join(words) if words else "no tools") + ". "
           "If the job is to make pictures, your own picture maker is part of it. Start no other "
           "agent for anything else, and never run the agentvoice command."]
    if cwd:
        out.append(f"Your working folder is {cwd}. Keep scratch files there; it is emptied "
                   "after each answer.")
    picked = (spec.get("settings") or {}).get("rules", {}).get("paths.write")
    if "edit" in tools and picked:
        folder = home + picked[1:] if picked.startswith("~/") else picked
        out.append("Outside that folder, change files only inside "
                   + json.dumps(folder, ensure_ascii=False) + ".")
    elif "edit" in tools:
        shown, hidden = [], 0
        for change in spec.get("changes") or ():
            if not isinstance(change, dict) or change.get("tool") != "edit":
                continue
            for pattern in change.get("paths") or ():
                plain = where_path(pattern)
                if plain:
                    shown.append(json.dumps(home + "/" + plain[2:], ensure_ascii=False))
                else:
                    hidden += 1
        if shown:
            out.append("Outside that folder, change only these files: " + ", ".join(shown) + "."
                       + (f" ({hidden} more are not shown here; ask before changing any other.)"
                          if hidden else ""))
        else:
            out.append("Outside that folder, change no file without asking first.")
    else:
        out.append("Change no files outside that folder.")
    out.append("You run in a closed box: only the folders named here are there, and a file you may "
               "not have looks as if it does not exist. Say so rather than look for a way round.")
    if spec.get("excludedPaths"):
        out.append(SECRETS)
        listed = _ignored(spec.get("ignoreFile"))
        if listed is None:
            out.append("Your list of private paths could not be read, so open no file at all.")
        elif listed:
            out.append("Nor these private paths (patterns as in a .gitignore): "
                       + ", ".join(json.dumps(x, ensure_ascii=False) for x in listed) + ".")
    for name, folder in skills:
        out.append(f"Before you start, read {json.dumps(str(folder) + '/SKILL.md')} and follow "
                   f"it: it is your skill {name}.")
    theme = desktop_theme(spec)
    if theme:
        out.append(theme)
    return "\n".join(out)


def _ignored(path) -> list[str] | None:
    """The patterns of the manifest's ignore file; [] for none, None when it
    cannot be read or is too long to be told."""
    if not path:
        return []
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read(8193)
    except (OSError, ValueError, TypeError):
        return None
    lines = [x.strip() for x in text.splitlines()]
    lines = [x for x in lines if x and not x.startswith("#")]
    return lines if len(text) <= 8192 and len(lines) <= 100 else None


# --- what a turn did --------------------------------------------------------------

#: Which of the manifest's tools a reported call is, by ACP's kind.
_KINDS = {"read": "read", "search": "read", "edit": "edit", "delete": "edit", "move": "edit",
          "execute": "shell", "fetch": "web"}
_PATHS = ("AbsolutePath", "TargetFile", "Path", "File", "DirectoryPath", "SearchPath")
_WORDS = ("CommandLine", "Url", "query", "Query")


def tool_of(call: dict) -> str:
    """"web", "read", "edit" or "shell"; "other" for a call that is none."""
    name = str(call.get("name") or "").lower()
    if "web" in name or "url" in name:
        return "web"
    return _KINDS.get(call.get("kind"), "other")


def _one_line(text: str) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in text[:4000]).split())
    return text if len(text) <= WHAT_MAX else text[:WHAT_MAX - 1] + "…"


class Did:
    """One turn's calls, from the program's stream. Never raises."""

    def __init__(self, spec: dict, cwd: str, skills=()):
        self.spec, self.cwd = spec, cwd
        self.skills = [str(folder) for _, folder in skills]
        self.calls: dict[str, dict] = {}

    def saw(self, call) -> None:
        """A `tool_call` or `tool_call_update` of the stream."""
        try:
            if not isinstance(call, dict):
                return
            key = str(call.get("toolCallId") or "")
            item = self.calls.get(key)
            if item is None:
                if len(self.calls) >= TURN_MAX:
                    return
                raw = call.get("rawInput")
                raw = raw if isinstance(raw, dict) else {}
                path = next((raw[k] for k in _PATHS if isinstance(raw.get(k), str) and raw[k]), "")
                words = "" if path else next(
                    (raw[k] for k in _WORDS if isinstance(raw.get(k), str) and raw[k]), "")
                tool = tool_of(call)
                try:
                    outside = self._outside(tool, path)
                except Exception:               # noqa: BLE001 -- said, never dropped
                    outside = "could not be checked"
                item = self.calls[key] = {
                    "at": int(time.time()), "tool": tool,
                    "name": _one_line(str(call.get("name") or ""))[:40],
                    "what": _one_line(path or words), "said": bool(words),
                    "how": "started", "outside": outside}
            status = call.get("status")
            if status in ("completed", "failed") and item["how"] != "refused":
                item["how"] = "done" if status == "completed" else "failed"
        except Exception:                       # noqa: BLE001 -- a log never stops a turn
            pass

    def refused(self, call) -> None:
        """The person's card for this call was not allowed."""
        self.saw(call)
        item = self.calls.get(str(call.get("toolCallId") or "")) if isinstance(call, dict) else None
        if item is not None:
            item["how"] = "refused"

    def _outside(self, tool: str, path: str) -> str:
        """Why the call is outside the approved job, "" when it is not, as
        far as its name and path tell."""
        import permission_hook
        tools = self.spec.get("appTools") or ()
        full = os.path.normpath(os.path.join(self.cwd, os.path.expanduser(path))) if path else ""
        mine = bool(full) and permission_hook._at_or_in(Path(full), self.cwd)
        skill = any(permission_hook._at_or_in(Path(full), f) for f in self.skills) if full else False
        if tool in ("read", "edit") and full and not mine and self.spec.get("excludedPaths"):
            import exclusions
            if not exclusions.judge_path(full, self.spec.get("ignoreFile") or None,
                                         self.cwd).allowed:
                return "a private path"
        if tool == "other" or mine or (tool == "read" and skill):
            return ""
        if tool == "shell" and any(str(t).startswith("cli:") for t in tools):
            return ""
        if tool not in tools:
            return "not one of its tools"
        if tool == "edit" and permission_hook.declared_edit(self.spec, full):
            return "not a file it declares"
        return ""

    def items(self) -> list[dict]:
        return list(self.calls.values())


def _file(agent_id: str) -> Path | None:
    if not isinstance(agent_id, str) or not _ID.fullmatch(agent_id):
        return None
    return paths.DATA_DIR / "app-activity" / f"{agent_id}.json"


def record(agent_id: str, items: list[dict], words: bool) -> bool:
    """Add a turn's `items` to the agent's log, the newest ITEMS_MAX kept.
    `words` False (the person saves no chats): the words of a search or a
    command are left out, since they can hold what was said; the file a call
    touched is always kept, or the log would say nothing. Never raises."""
    tmp = ""
    try:
        path = _file(agent_id)
        if path is None or not items:
            return False
        items = [{**x, "what": x["what"] if words or not x["said"] else ""} for x in items]
        items = [{k: v for k, v in x.items() if k != "said"} for x in items]
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent, 0o700)
        kept = (read(agent_id) + items)[-ITEMS_MAX:]
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new-")    # 0600
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "items": kept}, f, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except Exception:                           # noqa: BLE001 -- a log never stops a turn
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return False


def read(agent_id: str) -> list[dict]:
    """The agent's log, oldest first; [] for none or one that is not ours."""
    path = _file(agent_id)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as f:
            raw = f.read(FILE_MAX + 1)
        items = json.loads(raw)["items"] if len(raw) <= FILE_MAX else []
        out = []
        for x in items[-ITEMS_MAX:] if isinstance(items, list) else []:
            if isinstance(x, dict) and type(x.get("at")) is int and all(
                    isinstance(x.get(k), str) for k in ("tool", "name", "what", "how", "outside")):
                out.append({"at": x["at"], **{k: _one_line(x[k]) for k in
                                              ("tool", "name", "what", "how", "outside")}})
        return out
    except Exception:                           # noqa: BLE001 -- unreadable is no log
        return []


def forget(agent_id: str) -> None:
    """Delete the agent's log (it was removed). Never raises."""
    try:
        path = _file(agent_id)
        if path is not None:
            path.unlink(missing_ok=True)
    except OSError:
        pass
