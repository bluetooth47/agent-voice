"""Antigravity CLI (`agy`), headless, via `--output-format json`.

Google withdrew Gemini CLI for individual Code Assist accounts in June 2026
and pointed them here. Antigravity's CLI is included at every tier including
free, on a personal Google account, which is the arrangement an Omarchy user
is likely to have -- where Gemini now wants a billed API key.

Verified against agy 1.2.8 on 2026-09-23. A turn is one JSON object:

    {"conversation_id": "34acf3c8-...", "status": "SUCCESS",
     "response": "agentvoice ok\\n", "duration_seconds": 3.4,
     "num_turns": 1, "usage": {...}}

Two things about that envelope decide how this is written.

It is emitted on failure too, with `status` set to ERROR and a populated
`error` -- and **the process still exits 0**. An adapter that trusted the
exit code would report an authentication failure as a successful empty
answer, which in a voice interface is silence. `status` is the contract
here; the exit code carries no information.

`conversation_id` is returned in every output format and `--conversation`
resumes it, so conversation mode works without the process staying alive.

Since agy 1.6.1 a turn at "ask" runs through `agy acp` instead (the Agent
Client Protocol over stdio), because that is the one channel where agy asks
its client before a command or an edit and *waits*: `session/request_permission`
names the tool call and offers `allow_once` and `reject_once`, and the tool
runs only on the first. Each question becomes a card on the desk (cards.py),
and anything but a checked yes from the overlay -- silence, a lock, a stop,
an error here -- is answered with the reject option. "allow_always" is never
picked: it would be saved in agy's own settings, past anything Agent Voice
can take back. What agy does not ask about is not asked: an allow rule
or an "always allow" saved in agy's own settings runs silently, as it would
in agy's own terminal. Recorded on 2026-12-18 against 1.6.1, both answers, in
tests/fixtures/acp/. Print mode is kept for "trusted", whose flags were
recorded first, and for a turn with no tools (a chat's name), which must
never put a card up: plan mode in print soft-denies every tool and reports
it in `denied_actions`.

"edits" is *not* offered here, and `levels` is the authority on that. The
pieces look as though it could be: `--mode accept-edits` and `--add-dir`
describe a scope declaratively, ahead of time, which is roughly what the
level means. What is missing is the confinement -- there is no flag that
restricts what is reachable outside the added directory, and a hook cannot
supply one either, because in headless mode `allow` is ignored, so a hook
there can refuse and never permit (upstream issue #1053). Offering the level
under a name that means confinement on the same screen would import a
guarantee that is not here. See the note above `levels`.

An application agent runs here in a closed box (agy_sandbox.py), for the person
only and at Ask only, or it does not run. The box holds it to its folders: what
its rules, the private files and its declared changes leave out is not there,
and what it writes is judged and copied out after the turn. That is what
RULE_SUPPORT calls enforced. It is still called *focused* (`APP_SUPPORT`),
because the rest is told: agy decides what asks, a guard that agy itself loads
checks its tools, and the box cannot keep it from the Google sign-in agy runs
on or from sending out through Google what it reads (focused.DISCLOSURE, which
the person is shown before approving). Callers stay refused: nothing here can
limit what one agent could have it do for another. The turns behind each word:
tests/fixtures/app-agents/antigravity/box/ (agy 1.6.2, 2026-12-27), and
ask-turn.* beside it for agy with no box. `app_refusal()` checks the approval,
the program and who asked before every turn.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from typing import Iterator

from .base import (
    Adapter, Chunk, Drain, Watchdog, feed, installed, not_installed,
    stop_tree,
)
from .listed_models import ListedModels, parse_agy

#: `agy models` asks Google's server, so it is read through a file kept
#: fresh on a thread (listed_models.py), never on the publish path.
MODELS = ListedModels("agy", ["agy", "models"], parse_agy)


#: runtime.PERSON_CALLER, held equal by a test.
PERSON = "=person"
_UNUSABLE_SESSION = object()


class Antigravity(Adapter):
    name = "agy"
    remembers = True          # --conversation <id>, verified across two turns
    # At "ask" every command and edit agy asks about is a card (`agy acp`).
    guards_permissions = True
    # "edits" is deliberately absent, and it was offered here until it was
    # tested. Our "edits" means files *inside the project* change without
    # asking. `--mode accept-edits --add-dir <project>` does not mean that:
    # asked to write outside the project it did so and reported SUCCESS, both
    # with the default settings and with allowNonWorkspaceAccess turned off.
    # --add-dir adds to a workspace rather than restricting to one, and there
    # is no flag that restricts. Offering the level under a name that means
    # confinement elsewhere would import a guarantee that is not here; a user
    # would read it as the Claude Code behaviour, because that is what it says
    # on the same screen. It can come back when confinement can be shown.
    levels = ("ask", "trusted")

    # Application agent rules (G1 item 11). For the person "focused": what
    # stands in for the rule, told where it is only told. For callers
    # refused; each reason fits the 200 characters the tab shows. None may
    # become "enforced" while the agent can read agy's own sign-in and
    # Antigravity itself runs the check on its tools.
    _LEVEL = ("refused: Antigravity, not Agent Voice, decides what asks at Ask: in the recorded "
              "turns files were read and written in its closed box unasked, and only commands "
              "asked")
    _TOOLS = ("refused: its tools are checked by a guard Antigravity loads itself; in a recorded "
              "turn without it, a command ran in the closed box")
    _GUARD = ("refused: Antigravity runs a tool when its guard is missing, slow or broken "
              "(recorded), so no guard is sure to see every call")
    _EXCLUDED = ("refused: private files are not in its closed box, but the Google sign-in it "
                 "runs on is, and it can read that")
    APP_SUPPORT = {
        "person": {
            "level": ("focused: always Ask, but Antigravity decides what asks: commands do, "
                      "its files do not"),
            "tools": "focused: Antigravity checks them itself; if that fails, the closed box still stands",
            "fullGuard": "focused: a closed box in its place; what Antigravity reports is listed",
            "excludedPaths": ("focused: not in its closed box, all but its own Google sign-in, "
                              "which it can read"),
        },
        "callers": {
            "level": _LEVEL,
            "tools": _TOOLS,
            "fullGuard": _GUARD,
            "excludedPaths": _EXCLUDED,
            "callerLimit": ("refused: the caller word has no way into Antigravity's own "
                            "decisions about what asks, so lower-wins cannot apply"),
            "declaredChanges": ("refused: what it writes is held to its folders, but what it "
                                "sends out through Google for another agent is not"),
            "noCrewOut": ("refused: no crew server reaches its closed box, but what it reads "
                          "for one agent stays in its chats, for the next to ask about"),
        },
    }

    #: The rules of a settings file its closed box holds with the guard
    #: broken (the recorded turns in tests/fixtures/app-agents/antigravity/
    #: box/): what a rule leaves out is not in the box, and what it writes is
    #: judged again before it is saved. The other three would need every tool
    #: call seen, which only the guard sees, and agy runs a tool without it.
    _UNSEEN = ("refused: Antigravity's closed box holds folders, and only its own check "
               "sees each tool, which it runs without when that check fails")
    RULE_SUPPORT = {"paths.never": "enforced", "paths.only": "enforced",
                    "paths.write": "enforced", "files.contents": _UNSEEN,
                    "files.limit": _UNSEEN, "notes.write": _UNSEEN}

    def __init__(self, model: str | None = None, cwd: str | None = None,
                 spoken: bool = True, ask_permission: bool = True,
                 level: str = "ask", named: str = ""):
        self.model = model
        #: The extra agent this is, or "" for the main one: whose name goes
        #: on a card. Words on the card only; it never decides anything.
        self.named = named
        self._cancelled = False
        self.spoken = spoken
        self.cwd = cwd or os.getcwd()
        self.ask_permission = ask_permission
        # ask_permission is the older two-state flag the loop still passes;
        # `level` refines it where the backend can tell the difference.
        self.level = level if level in self.levels else (
            "ask" if ask_permission else "trusted")
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    @staticmethod
    def app_problem() -> str:
        """Why no application agent can run here now ("" when one can):
        another agy than the tested one, or a box this computer can't make."""
        import agy_sandbox
        return agy_sandbox.why_not()

    @staticmethod
    def app_boxed() -> bool:
        """Whether an application agent here is known to run in the closed box
        and nowhere else: `_send_focused` makes one or starts nothing, and one
        was made on this computer. Finds out, for the next time asked."""
        import agy_sandbox
        if agy_sandbox.known_to_work():
            return True
        agy_sandbox.try_soon()
        return False

    @staticmethod
    def app_disclosure() -> str:
        """What the person is told, before approving and after, of what
        nothing here holds."""
        import focused
        return focused.DISCLOSURE

    @staticmethod
    def app_brief() -> str:
        """The disclosure's one short line, for the card and the Crew map."""
        import focused
        return focused.BRIEF

    @staticmethod
    def app_line() -> str:
        """The top line, of an agent that may start here."""
        import focused
        return focused.LINE

    def available(self) -> bool:
        return installed("agy")

    @classmethod
    def models(cls) -> list[dict]:
        """The models this account may use, as `agy models` lists them."""
        if not installed("agy"):
            return []
        return MODELS.get()

    def why_unavailable(self) -> str:
        if not installed("agy"):
            return not_installed("agy")
        return "Antigravity is not signed in — run: agy"

    def posture(self, level: str) -> str:
        if level == "trusted":
            return "trusted — never asks, not confined to the project"
        return "asks before commands and edits — Antigravity decides which tools those are"

    def prompt_line(self, text: str) -> str:
        """The turn, as one NDJSON message for `--input-format stream-json`.

        agy is the one CLI here whose `-p` will not read a prompt from stdin:
        with no value it prints help, and it swallows the next flag as its
        prompt if given one. Its only path that keeps spoken text out of argv
        -- where /proc makes it world readable -- is the stream protocol, so
        that is what this uses. The schema was found by asking: `{"event":
        "user"}` answers "missing the message field", and the message is
        Claude-shaped.
        """
        prompt = self.with_preamble(text)
        return json.dumps({"event": "user",
                           "message": {"role": "user",
                                       "content": [{"type": "text",
                                                    "text": prompt}]}}) + "\n"

    #: A JSON-RPC prompt on stdin (`agy acp`, at "ask"), or one stream-json
    #: line on stdin, which is then closed (print mode).
    prompt_channel = "on stdin, as a JSON-RPC prompt or one stream-json line"

    def _asks(self) -> bool:
        """Whether this turn goes through `agy acp`, where a tool is a card.
        A turn with no tools never does: nothing may put a card up for it."""
        return self.level != "trusted" and not self.no_tools

    def _argv(self, text: str, session_id: str | None) -> list[str]:
        if self._asks():
            # The prompt, the model, the mode and the session all travel as
            # JSON-RPC on stdin; nothing of the turn is in argv.
            return ["agy", "acp"]
        # `-p=` with an empty attached value, because `-p` followed by a flag
        # takes that flag as the prompt and says so.
        argv = ["agy", "-p=",
                "--input-format", "stream-json",
                "--output-format", "stream-json",
                # The workspace is the project the user chose; without this the
                # agent's idea of "here" is wherever the daemon happens to be.
                "--add-dir", self.cwd,
                # Bounded so a wedged turn cannot outlive the watchdog and
                # leave an orphan holding the microphone's attention.
                #
                # Worth being clear about what this costs: agy's
                # --print-timeout is a *total* limit, not an idle one, so
                # unlike every other backend here a long agy task is cut off
                # at 90s even while it is working. The alternative is an
                # orphan `agy` with no way to notice it, and the watchdog
                # cannot tell the difference from out here -- agy emits one
                # JSON document at the end rather than streaming, so there is
                # nothing to poke the watchdog with in between. Raise
                # idle_timeout_s if agy is the backend doing real work.
                "--print-timeout", f"{int(self.idle_timeout_s)}s"]
        if self.level == "trusted" and not self.no_tools:
            # A turn with no tools (a chat's name) is held in plan mode even
            # for a trusted agent: nothing it is asked may run anything.
            argv.append("--dangerously-skip-permissions")
        else:
            # accept-edits only if this adapter still claims to support it.
            # It does not today, so this is the second lock on the same door.
            accepts = (self.level == "edits" and "edits" in self.levels
                       and not self.no_tools)
            argv += ["--mode", "accept-edits" if accepts else "plan"]
        if self.model:
            argv += ["--model", self.model]
        if session_id:
            argv += ["--conversation", session_id]
        return argv

    def _claimed(self) -> bool:
        """Whether this launch's id is one an application agent claims (an
        approval entry or a manifest folder: runtime.Config.app_claimed, a
        name lookup with nothing hashed; G1 item 9's one rule). No id (""
        as adapters.load gives it, or None) is not. Anything else that is
        not a string is, falsey or not (0, False, [], b""), and so is a
        lookup that fails."""
        named = self.named
        if named is None or named == "":
            return False
        if not isinstance(named, str):
            return True
        try:
            from runtime import Config
            return bool(Config().app_claimed(named))
        except Exception:               # noqa: BLE001 -- unsure is refused, not let through
            return True

    #: This turn's launch check (runtime.AppLaunch), log (focused.Did) and
    #: closed box (agy_sandbox.Box), for an application agent; None for any
    #: other agent.
    _focus = None
    _did = None
    _box = None

    def app_refusal(self) -> str:
        """Why this adapter starts nothing ("" when it may). An application
        agent's launch is one handed a caller word or an approval
        fingerprint, or named with an id an application agent claims (which
        is the launch that lost both words). It goes ahead only for the
        person, at Ask, with tools, and when runtime.app_launch_check, read
        fresh before every turn, finds its approval and program hold. Every
        read is inside the try, and anything that raises refuses."""
        self._focus, self._refusal_code = None, ""
        head = "Antigravity cannot run an application agent, so nothing was started"
        try:
            from runtime import app_launch_check
            caller, fingerprint = self.caller, self.app_fingerprint
            # Handed over is anything but None or "", whatever its type, as
            # for the id: 0, False, b"" or [] is a malformed marker, not none.
            if (caller in (None, "") and fingerprint in (None, "")
                    and not self._claimed()):
                return ""
            if not all(isinstance(v, str) and v for v in (self.named, caller, fingerprint)):
                return f"{head}: its launch lacked its id, who asked or its approval"
            if self.level != "ask" or self.no_tools:
                return f"{head}: a focused agent runs at Ask only, where its cards are"
            got = app_launch_check(self.named, fingerprint, caller, self)
            if got.why or not isinstance(got.spec, dict):
                self._refusal_code = got.code
                return f"{head}: {got.why or 'its approval could not be read'}"
            self._focus = got
            return ""
        except Exception:               # noqa: BLE001 -- the refusal stands without its reason
            return head

    #: The fixed code of the last app_refusal's reason, "" for none.
    _refusal_code = ""
    #: Whether the turn under way has its agent's one place (collab.py).
    has_place = False

    def _refused(self, why: str, said: str = "") -> str:
        """`why`, app_refusal's, as the turn's error: with its code when an agent
        asked, which is told by that and never the sentence."""
        text = f"{said}{why}"
        if self.caller == PERSON or not self._refusal_code:
            return text
        from .claude_code import Refusal
        return Refusal(self._refusal_code, text)

    def _folder(self) -> str:
        """The folder agy works in: in its box, for an application agent."""
        if self._focus is None:
            return self.cwd
        import agy_sandbox
        return agy_sandbox.WORK

    #: The throwaway working folder a launch for an agent was given. Its box
    #: has one in memory instead, so this one only has to go.
    app_scratch = None

    def _drop_scratch(self) -> None:
        folder, self.app_scratch = self.app_scratch, None
        if folder is not None:
            from runtime import remove_app_work
            remove_app_work(folder, None)

    def _focus_skills(self) -> list[tuple[str, str]]:
        """(name, folder) of each skill the approved manifest names: where
        its files, as this turn's check hashed them, are in the box."""
        import agy_sandbox
        return [(sk.name, agy_sandbox.skill_folder(sk.name)) for sk in self._focus.agent.skills]

    def preamble_pieces(self) -> list[tuple[str, str]]:
        """A focused application agent is told its whole brief, which says
        where it may write too, in place of where_line."""
        out = super().preamble_pieces()
        if self._focus is None:
            return out
        import focused
        return ([x for x in out if x[0] != "where"]
                + [("brief", focused.brief(self._focus.spec, self._focus_skills(), self._folder()))])

    #: What allows this caller now, as whoever launches for one words it (when
    #: the switch was confirmed, the link): set before a turn. A change of it
    #: starts a new chat, and none at all refuses the turn.
    call_grant: str = ""
    #: Whether that caller may still ask it, all of it read now (its link,
    #: quarantine, the switch and when it was set): why not, or "". Set with
    #: call_grant. Asked before its box is made and before anything it
    #: wrote is saved, since the daemon's own look comes only every so often.
    call_judge = None

    def _call_refusal(self) -> str:
        """Why whoever asks may not any more, "" when they may, or it is the
        person. What can't be judged is refused."""
        if self.caller == PERSON:
            return ""
        try:
            why = self.call_judge()
            return why if isinstance(why, str) else "whether it may still be asked can't be told"
        except Exception as e:          # noqa: BLE001 -- closed
            return f"whether it may still be asked could not be checked ({type(e).__name__})"

    def _rule_sets(self) -> list:
        """Every set of rules this turn is held to: its own, its asker's, and
        the person's shared list (`apprules.sets_for`)."""
        import agy_sandbox
        import apprules
        from runtime import Config
        if hasattr(apprules, "sets_for"):
            sets, why = apprules.sets_for(Config(), self._focus.spec, self.caller)
            if why:
                raise agy_sandbox.Refused(why)
            return [s for s in sets if s]
        shared, rules = _shared_list(), self._focus.spec["settings"]["rules"]
        return ([rules] if rules else []) + ([{"paths.never": shared}] if shared else [])

    def _asked_by(self) -> dict:
        """What the box is told of the application agent asking, when that one
        has private paths of its own: nothing otherwise."""
        import agy_sandbox
        import apprules
        from runtime import Config
        if self.caller == PERSON:
            return {}
        held, why = apprules.exclusion_specs(Config(), self._focus.spec, self.caller)
        if why:
            raise agy_sandbox.Refused(why)
        others = [one for one in held if one["id"] != self._focus.spec["id"]]
        return {"asked_by": others} if others else {}

    def _asker(self) -> dict:
        """Whose chat this turn is in, for agy_sandbox.prepare."""
        if self.caller == PERSON:
            return {"asker": "", "grant": ""}
        if not isinstance(self.call_grant, str) or not self.call_grant:
            import agy_sandbox
            raise agy_sandbox.Refused("what lets this agent ask it was not said")
        return {"asker": self.caller,
                "grant": json.dumps([self.app_fingerprint, self.call_grant])}

    def _send_focused(self, text: str, session_id: str | None) -> Iterator[Chunk]:
        """An application agent's turn: in its closed box, or not at all. What
        it wrote is saved once the box has ended, if the turn was finished;
        its line in the log is written however it ends."""
        import agy_sandbox
        import focused
        box = place = None
        did = self._did = focused.Did(self._focus.spec, self._folder(), self._focus_skills())
        try:
            why = ""
            try:
                asked = self._asker()
                place = agy_sandbox.Place(self.named, asked["asker"])
                if not place.take():
                    # Someone else's turn with this agent. Said, so a wait is
                    # not taken for a hang; to an agent as an aside, since its
                    # reply is what it is handed.
                    busy = (f"{self._focus.spec['label']} is busy with someone else's request. "
                            "This one goes on as soon as that is done.\n\n")
                    place.release()     # a reader that stops here holds nobody up
                    yield Chunk(thinking=busy) if place.asker else Chunk(text=busy)
                    until = time.monotonic() + agy_sandbox.WAIT_S["asker" if place.asker
                                                                 else "person"]
                    while not self._cancelled and not place.take():
                        if time.monotonic() > until:
                            raise agy_sandbox.Refused(agy_sandbox.STILL_BUSY)
                        time.sleep(0.1)
                    # What was checked before the wait may have changed in it.
                    if not self._cancelled:
                        self.has_place = True
                        if place.asker:
                            yield Chunk()       # nothing to say: its place came free
                        why = self._refused(self.app_refusal())
                self.has_place = True
                if not why and not self._cancelled:
                    why = self._call_refusal()
                    why = why and f"nothing was started: {why}"
                if not why and not self._cancelled:
                    box = agy_sandbox.prepare(self._focus.spec, self._focus.agent,
                                              self._rule_sets(), place, asked["grant"],
                                              **self._asked_by())
            except agy_sandbox.Refused as e:
                why = f"nothing was started: {e}"
            except OSError as e:
                why = f"nothing was started: whether it is busy can't be told ({e.strerror or e})"
            if box is None and place is not None:
                place.release()         # before anything is said: a reader may take its time
            if why:
                if not self._cancelled:
                    yield Chunk(error=why)
                return
            if self._cancelled:
                return
            spec = self._focus.spec
            self.instructions = spec.get("instructions") or ""
            self.model = spec.get("model") or None
            self._box = box
            box.cancelled = lambda: self._cancelled
            if box.chat is not None:
                session_id = box.chat_id or None    # this asker's own, never one handed in
            done = None
            for chunk in self._send_acp(text, session_id):
                if chunk.session_id:
                    box.began_chat(chunk.session_id)
                if chunk.done:
                    done = chunk        # said once what it wrote is in place
                else:
                    yield chunk
            if not box.ended():
                yield Chunk(error="its closed box could not be shown to have ended, so nothing "
                                  "it wrote was saved")
            elif done is not None and not self._cancelled:
                # The approval, the choices and the lists, read again: a turn
                # can be long, and what it saves is held to what holds now. So is
                # whether its asker may still ask it.
                why = self.app_refusal() or self._call_refusal()
                if why:
                    yield Chunk(error=self._refused(why, "nothing it wrote was saved: "))
                    return
                try:
                    box.judge_again(self._focus.spec, self._rule_sets(), **self._asked_by())
                except agy_sandbox.Refused as e:
                    yield Chunk(error=f"nothing it wrote was saved: {e}")
                    return
                if not self._cancelled:
                    yield from _saved(box, asked=self.caller != PERSON)
                if not self._cancelled:
                    yield done
        finally:
            self._did = None
            self._box = None
            if box is not None:
                box.release()
            elif place is not None:
                place.release()
            focused.record(self.named, did.items(), words=_keeps_words())
            self._drop_scratch()

    def send(self, text: str, session_id: str | None = None) -> Iterator[Chunk]:
        self._cancelled = self.has_place = False
        why = self.app_refusal()
        if why:
            yield Chunk(error=self._refused(why))
            return
        if self._focus is not None:
            yield from self._send_focused(text, session_id)
            return
        if self._asks():
            yield from self._send_acp(text, session_id)
            return
        argv = self._argv(text, session_id)
        try:
            proc = subprocess.Popen(argv, cwd=self.cwd, stdin=subprocess.PIPE,
                                    start_new_session=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, bufsize=1)
        except OSError as e:
            yield Chunk(error=f"could not start Antigravity: {e}")
            return
        self._launched(argv, proc)          # phase M16: Agents → Advanced
        feed(proc, self.prompt_line(text))

        # Drained in the background from here on: stderr is a 64KB pipe
        # and it is not read until stdout ends, so a chatty CLI fills it,
        # blocks on its next write, and stops producing stdout -- which the
        # watchdog then reports as "stopped responding".
        Drain(proc.stderr)

        with self._lock:
            self._proc = proc
        dog = Watchdog(proc, self.idle_timeout_s)

        payload: dict = {}
        try:
            # The envelope is one object, but it is not necessarily the only
            # line: diagnostics share stdout. Keep the last thing that parses
            # as an object carrying a status, and ignore the rest.
            for line in proc.stdout:
                dog.poke()
                line = line.strip()
                if not line or not line.startswith("{"):
                    continue
                try:
                    candidate = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(candidate, dict):
                    continue
                # stream-json wraps the envelope: {"event":"result","result":
                # {...}}. The inner object carries the same status, response
                # and conversation_id the flat `json` output did, so
                # unwrapping is the whole change the protocol switch needed.
                if candidate.get("event") == "result":
                    inner = candidate.get("result")
                    if isinstance(inner, dict):
                        payload = inner
                elif "status" in candidate:
                    payload = candidate
            proc.wait()
            if dog.fired:
                yield Chunk(error=f"Antigravity stopped responding after {dog.idle_s:.0f}s")
                return
        finally:
            dog.stop()
            with self._lock:
                self._proc = None
            for stream in (proc.stdout, proc.stderr):
                try:
                    stream.close()
                except Exception:
                    pass

        if not payload:
            yield Chunk(error="Antigravity returned nothing this adapter could read")
            return

        conversation = str(payload.get("conversation_id") or "")
        if conversation:
            yield Chunk(session_id=conversation)

        # Never the exit code: agy exits 0 on authentication failure.
        if str(payload.get("status", "")).upper() != "SUCCESS":
            yield Chunk(error=str(payload.get("error") or "Antigravity failed the turn"))
            return

        response = str(payload.get("response") or "").strip()
        if response:
            yield Chunk(text=response)
        elif not self.no_tools:
            # A refused tool ends the turn with an empty reply and the
            # refusal only here; spoken as nothing, it sounded like the
            # agent giving up mid-sentence (seen 2026-12-18).
            what = refused_words(payload.get("denied_actions"))
            if what:
                yield Chunk(text=f"Antigravity was not allowed to {what}, so nothing ran.")
        yield Chunk(done=True)

    def cancel(self) -> None:
        self._cancelled = True
        with self._lock:
            proc = self._proc
        if proc and proc.poll() is None:
            try:
                self._end(proc, signal.SIGTERM)
            except Exception:
                pass
        self._drop_scratch()

    def _end(self, proc, sig=signal.SIGKILL) -> None:
        """End `proc`, and with it the box it is only the client of: killing
        the client alone leaves agy running in its unit."""
        box = self._box
        if box is not None:
            box.stop()
        stop_tree(proc, sig)

    # --- at "ask": `agy acp`, where a tool is a card --------------------------

    def _send_acp(self, text: str, session_id: str | None) -> Iterator[Chunk]:
        box = self._box
        argv = box.argv if box is not None else self._argv(text, session_id)
        try:
            proc = subprocess.Popen(argv, cwd=self.cwd, stdin=subprocess.PIPE,
                                    start_new_session=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, bufsize=1)
        except OSError as e:
            yield Chunk(error=f"could not start Antigravity: {e}")
            return
        self._launched(argv, proc)
        if box is not None:
            box.launched()
        said = Drain(proc.stderr)
        with self._lock:
            self._proc = proc
        if box is not None and self._cancelled:
            self._end(proc)             # stopped while its box was being made
        dog = Watchdog(proc, self.idle_timeout_s, on_timeout=lambda: self._end(proc))
        rpc = _Rpc(proc, dog)
        # `heard`: whether anything was said since the last refusal. "Let me
        # check" followed by a refused command is a turn that stops short.
        turn = {"talking": False, "heard": False, "denied": []}
        try:
            for chunk in self._acp_turn(rpc, proc, dog, text, session_id, turn):
                if chunk.error and box is not None and not dog.fired:
                    chunk.error = _box_error(proc, said) or chunk.error
                yield chunk
        except (OSError, ValueError):
            # A pipe that broke under us: the process is gone or going. The
            # reading side reports how; a stop says nothing.
            if not self._cancelled:
                yield Chunk(error="Antigravity stopped before the turn ended")
        finally:
            dog.stop()
            # The process first, then its pipes: closing stderr while the
            # drain thread is blocked reading it waits on that read, which a
            # live agy never ends.
            try:
                proc.stdin.close()
            except Exception:
                pass
            if proc.poll() is None:
                try:
                    self._end(proc, signal.SIGTERM)
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        self._end(proc)
                    except Exception:
                        pass
            for stream in (proc.stdout, proc.stderr):
                try:
                    stream.close()
                except Exception:
                    pass
            with self._lock:
                self._proc = None

    def _acp_turn(self, rpc, proc, dog, text, session_id, turn) -> Iterator[Chunk]:
        call = lambda method, params: self._call(rpc, proc, dog, method, params, turn)  # noqa: E731
        # fs and terminal off: agy reads and runs things itself, and asks.
        if (yield from call("initialize", {"protocolVersion": 1,
                                           "clientCapabilities": {}})) is None:
            return
        sid = None
        if session_id:
            # A chat agy no longer has (cleaned up, another account) starts
            # a new one rather than failing every turn after it.
            loaded = yield from call("session/load", {
                "sessionId": session_id, "cwd": self._folder(), "mcpServers": []})
            if loaded is None:
                return
            if loaded is not _UNUSABLE_SESSION:
                sid = session_id
            elif self._cancelled or proc.poll() is not None:
                return
        if sid is None:
            made = yield from call("session/new", {"cwd": self._folder(), "mcpServers": []})
            if made is None:
                return
            sid = made.get("sessionId")
            if not isinstance(sid, str) or not sid:
                yield Chunk(error="Antigravity started no conversation")
                return
        yield Chunk(session_id=sid)
        if self.model:
            if (yield from call("session/set_model",
                                {"sessionId": sid, "modelId": self.model})) is None:
                return
        # Always set, never assumed: a saved `agentMode` of "auto" approves
        # commands it judges safe without asking anyone. If agy will not
        # take "default", the turn does not run in whatever mode it has.
        if (yield from call("session/set_mode",
                            {"sessionId": sid, "modeId": "default"})) is None:
            return
        turn["talking"] = True
        done = yield from call("session/prompt", {
            "sessionId": sid,
            "prompt": [{"type": "text", "text": self.with_preamble(text)}]})
        if done is None:
            return
        if self._box is not None and done.get("stopReason") != "end_turn":
            # Cut short on agy's side: what it wrote may be half of something.
            yield Chunk(error="Antigravity stopped before it finished, so nothing it wrote was saved")
            return
        if turn["denied"] and not turn["heard"]:
            what = turn["denied"][-1]
            yield Chunk(text=f"I needed your permission to {what}, and did not get it, "
                             "so I stopped.")
        yield Chunk(done=True)

    def _call(self, rpc, proc, dog, method, params, turn) -> Iterator[Chunk]:
        """Send one request and read until its answer: the result (a dict,
        {} when empty), or None once the turn cannot go on, having said why
        unless stopped. A chat that can't be loaded for good is replaced.
        Every notification and request agy sends meanwhile is handled on the way."""
        rid = rpc.request(method, params)
        while True:
            line = proc.stdout.readline()
            if not line:
                proc.wait()
                if self._cancelled:
                    return None
                if dog.fired:
                    yield Chunk(error=f"Antigravity stopped responding after {dog.idle_s:.0f}s")
                else:
                    yield Chunk(error="Antigravity stopped before the turn ended")
                return None
            msg = _parse(line)
            if msg is None:
                continue
            # Only a message is a sign of life: chatter on stdout must not
            # keep an unanswered request waiting for ever.
            dog.poke()
            if msg.get("id") == rid and "method" not in msg:
                if "error" in msg:
                    if self._cancelled:
                        return None
                    error = _error_text(msg["error"], method)
                    if method in ("session/load", "session/prompt") and not dog.fired:
                        import failure
                        kind = failure.classify(error)
                        gone = failure.forgets_conversation(kind)
                        box = self._box
                        if gone and box is not None and box.chat_id == params["sessionId"]:
                            box.began_chat("")
                        # agy's words for a chat it no longer has are not
                        # recorded, so one nothing here knows is replaced too:
                        # only an error known to pass keeps the chat.
                        if method == "session/load" and proc.poll() is None \
                                and (gone or kind == "unknown"):
                            return _UNUSABLE_SESSION
                    yield Chunk(error=error)
                    return None
                result = msg.get("result")
                return result if isinstance(result, dict) else {}
            name = msg.get("method")
            if name == "session/update":
                if turn["talking"]:
                    if self._did is not None:
                        self._did.saw(_tool_call(msg.get("params")))
                    for chunk in _update_chunks(msg.get("params")):
                        turn["heard"] = turn["heard"] or bool(chunk.text.strip())
                        yield chunk
            elif name is not None and "id" in msg:
                if name == "session/request_permission":
                    rpc.reply(msg["id"], self._permission(msg.get("params"), proc, dog, turn))
                else:
                    rpc.refuse(msg["id"], name)

    def _permission(self, params, proc, dog, turn) -> dict:
        """agy's question as a card, answered with the option it offered:
        allow_once on a checked yes from the overlay, reject_once on
        anything else. Never raises; every failure is the refusal."""
        refuse = {"outcome": {"outcome": "cancelled"}}
        what = "use a tool"
        call: dict = {}
        try:
            params = params if isinstance(params, dict) else {}
            options = [o for o in params.get("options") or []
                       if isinstance(o, dict) and isinstance(o.get("optionId"), str)]

            def offered(kind):
                return next((o["optionId"] for o in options if o.get("kind") == kind), None)

            no = offered("reject_once")
            if no:
                refuse = {"outcome": {"outcome": "selected", "optionId": no}}
            call = params.get("toolCall")
            call = call if isinstance(call, dict) else {}
            what = refused_words([{"kind": call.get("kind"), "display_name": call.get("name")}]) \
                or what
            yes = offered("allow_once")
            card = self._card(call)
            if not card["summary"].strip():
                # Nothing to show the person: a yes would approve a call
                # nobody saw. Refused without a card.
                yes = None
            if not yes:
                return self._denied(turn, what, call, refuse)

            def stop() -> bool:
                dog.poke()              # a card waiting is not a hung agy
                return self._cancelled or proc.poll() is not None

            import permission_hook
            answer = permission_hook.ask_card(card, stop=stop)
            dog.poke()
            if isinstance(answer, dict) and answer.get("allow") is True and self._still_may():
                return {"outcome": {"outcome": "selected", "optionId": yes}}
        except Exception:               # noqa: BLE001 -- every failure is a no
            pass
        return self._denied(turn, what, call, refuse)

    def _still_may(self) -> bool:
        """After a yes on a card, which can be up for minutes: whether this
        application agent, and whoever asked it, may still go on."""
        if self._focus is None:
            return True                 # a voice agent: the yes is all there is
        kept = self._focus
        try:
            return not self.app_refusal() and not self._call_refusal()
        finally:
            self._focus = kept          # the turn is still of what it began with

    def _denied(self, turn, what: str, call: dict, refuse: dict) -> dict:
        turn["denied"].append(what)
        turn["heard"] = False
        if self._did is not None:
            self._did.refused(call)
        return refuse

    def _card(self, call: dict) -> dict:
        """The card for one of agy's tool calls. `input` is the call as agy
        sent it, kept by the daemon; the summary is what the person reads."""
        raw = call.get("rawInput")
        raw = raw if isinstance(raw, dict) else {}
        summary = ""
        for key in ("CommandLine", "AbsolutePath", "TargetFile", "Path", "File",
                    "DirectoryPath", "SearchPath", "Url"):
            if isinstance(raw.get(key), str) and raw[key]:
                summary = raw[key]
                break
        if not summary:
            summary = str(call.get("title") or "")
        # Cut, but never silently: a long command shown short is a card that
        # lies about what it asks (the hook's rule).
        shown, cut = summary[:400], max(0, len(summary) - 400)
        if cut:
            shown += f"… (+{cut} more characters, {summary.count(chr(10)) + 1} lines)"
        return {"tool": str(call.get("name") or call.get("kind") or "Antigravity tool"),
                "who": self.named,
                "label": self._label(),
                # Who asked an application agent for this; the desk makes the
                # card's "for Sora, for you" out of it.
                "caller": (self.caller or "") if self._focus is not None else "",
                "summary": shown,
                "truncated": cut,
                "length": len(summary),
                "input": raw,
                # "Allow everything in this chat" is the hook's, kept per
                # agent in files only it reads; not offered here.
                "sessionWide": False}

    def _label(self) -> str:
        try:
            from runtime import Config
            cfg = Config()
            if not self.named:
                return cfg.main_label()
            spec = cfg.agent_by_id(self.named)
            return spec["label"] if spec else self.named
        except Exception:               # noqa: BLE001 -- words on a card
            return self.named


class _Rpc:
    """The writing half of one `agy acp` process: requests out, answers to
    agy's own requests back. One line of JSON each."""

    def __init__(self, proc, dog) -> None:
        self._proc = proc
        self._dog = dog
        self._next = 0

    def _write(self, msg: dict) -> None:
        self._proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def request(self, method: str, params: dict) -> int:
        self._next += 1
        self._write({"jsonrpc": "2.0", "id": self._next, "method": method, "params": params})
        self._dog.poke()
        return self._next

    def reply(self, rid, result: dict) -> None:
        self._write({"jsonrpc": "2.0", "id": rid, "result": result})

    def refuse(self, rid, method: str) -> None:
        """A request this client does not serve (file system, terminal):
        refused at once, so agy is never left waiting on it."""
        self._write({"jsonrpc": "2.0", "id": rid,
                     "error": {"code": -32601, "message": f"{method} is not offered"}})


def _parse(line: str) -> dict | None:
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        msg = json.loads(line)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) else None


def _error_text(error, method: str) -> str:
    if isinstance(error, dict) and isinstance(error.get("message"), str) and error["message"]:
        return error["message"]
    return f"Antigravity refused {method}"


def _box_error(proc, said) -> str:
    """Why the box never came to running agy, "" when it did."""
    import agy_guard
    if agy_guard.UP in said.text():
        return ""
    if proc.poll() == agy_guard.NO_GUARD:
        return "nothing was started: the check on its tools did not work in its closed box"
    return "nothing was started: its closed box could not be made"


def _shared_list() -> list:
    """The person's list of what no agent may touch, or a refusal: one that
    cannot be read cannot be held."""
    import agy_sandbox
    import appreport
    from runtime import Config
    got, why = appreport.never_touch(Config())
    if why:
        raise agy_sandbox.Refused(f"your list of what no agent may touch can't be used ({why})")
    return got


#: To an agent that asked: which file and why would tell it what else is there,
#: or what the person keeps from it.
NOT_ALL_SAVED = "Agent Voice did not save everything it made."


class SaveNotice(str):
    """Agent Voice's saving result, which goes before model text in capped replies."""


def _saved(box, asked: bool = False) -> Iterator[Chunk]:
    """Save what the turn wrote, tell the daemon each file (its page counts
    them, and may open one), and say what was not saved: to the person which
    and why, to an agent (`asked`) only that."""
    saved, not_saved, made = box.collect()
    renamed = getattr(box, "renamed", ())
    made = [path for path in made if path not in renamed]
    for path in saved:
        call = f"saved:{path}"
        yield Chunk(activity={"name": "Write", "input": {"file_path": path}, "id": call,
                              "helper": False})
        yield Chunk(tool_done=call)
    if not_saved and asked:
        yield Chunk(text=SaveNotice(f"\n\n{NOT_ALL_SAVED}"))
    if renamed and asked:
        yield Chunk(text=SaveNotice("\n\nAgent Voice saved a file under a different name."))
    elif renamed:
        for path in renamed:
            yield Chunk(text=f"\n\nAgent Voice kept the existing file and saved the new one as {path}.")
    if made:
        said = "\n\nAgent Voice saved " + ("the picture as " if len(made) == 1
                                           else "the pictures as ") + ", ".join(made) + "."
        yield Chunk(text=SaveNotice(said) if asked else said)
    if not_saved and not asked:
        more = len(not_saved) - 1
        yield Chunk(text=f"\n\nAgent Voice did not save {not_saved[0]}"
                         + (f", and {more} more" if more else "") + ".")


def _keeps_words() -> bool:
    """Whether the person saves chats: what a focused agent searched for or
    ran is kept in its log only then. Unsure is no."""
    try:
        from runtime import Config
        return Config().get_bool("saveChats") is True
    except Exception:                   # noqa: BLE001
        return False


def _tool_call(params) -> dict | None:
    """The tool call one `session/update` reports, or None."""
    update = params.get("update") if isinstance(params, dict) else None
    if isinstance(update, dict) and update.get("sessionUpdate") in ("tool_call",
                                                                    "tool_call_update"):
        return update
    return None


def _update_chunks(params) -> list[Chunk]:
    """What one `session/update` adds to the turn: words, thinking, and a
    tool marker when a tool call starts. Everything else is agy's own
    bookkeeping (usage, titles, commands)."""
    update = params.get("update") if isinstance(params, dict) else None
    if not isinstance(update, dict):
        return []
    kind = update.get("sessionUpdate")
    content = update.get("content")
    words = content.get("text") if isinstance(content, dict) else None
    if kind == "agent_message_chunk" and isinstance(words, str) and words:
        return [Chunk(text=words)]
    if kind == "agent_thought_chunk" and isinstance(words, str) and words:
        return [Chunk(thinking=words)]
    if kind == "tool_call":
        name = update.get("name") or update.get("kind")
        if isinstance(name, str) and name:
            return [Chunk(tool=name)]
    return []


#: What a refused tool would have done, for a sentence said out loud. By
#: ACP's tool kind first, then by the names print mode reports.
_KIND_WORDS = {"execute": "run a command", "read": "read a file",
               "edit": "change a file", "delete": "delete a file",
               "move": "move a file", "search": "search the files",
               "fetch": "fetch a web page"}
_NAME_WORDS = {"run_command": "run a command", "readfile": "read a file",
               "read_file": "read a file", "write_file": "write a file",
               "writefile": "write a file", "bash": "run a command"}


def refused_words(denied) -> str:
    """The first refused action as words ("run a command"), or "" for
    none. Never quotes the tool's own text: that is the model's, and this
    is spoken."""
    if not isinstance(denied, list):
        return ""
    for item in denied:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if isinstance(kind, str) and kind in _KIND_WORDS:
            return _KIND_WORDS[kind]
        for key in ("display_name", "action"):
            name = item.get(key)
            if isinstance(name, str) and name.lower() in _NAME_WORDS:
                return _NAME_WORDS[name.lower()]
        return "use one of its tools"
    return ""
