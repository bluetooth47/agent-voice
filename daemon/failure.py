"""Why an agent turn failed, in words that are safe to say and to log.

Every failure used to be "Sorry, the agent failed." aloud and "agent error
(text withheld)" in the journal. Both were right to withhold the text: a CLI
that rejects its input often quotes it back, so the error message is speech
as surely as the reply is. But it left nothing to act on. Five turns in a
row failed in this machine's journal on 2026-11-15, about ten seconds each,
and there is no way to tell now whether that was a usage limit, an expired
login or the network.

So the text is *classified* rather than repeated. classify() reads it and
returns one of a fixed set of kinds; spoken() turns a kind into a sentence.
Neither ever puts any of the original text into what is said or logged --
with one exception, a usage limit's reset time, which is extracted by a
pattern that can only match a clock time.

Two kinds also mean the conversation itself is unusable -- it is too long,
or the CLI no longer has it -- and every later turn would fail the same way
until something dropped it. forgets_conversation() says which.
"""
from __future__ import annotations

import re
import time

#: The person's extra flags and variables refused (phase M17), as
#: launch_extras.checked and checked_env begin them: the head, then one of
#: their four reasons' own openings (refusal, env_refusal, checked_env).
#: From the start of the error only (a "LaunchRefused: " ahead of it
#: allowed), so a CLI's message that quotes the words somewhere is not one.
_EXTRAS = (r"\A(?:[A-Za-z]+: )?agent voice did not start it: "
           r"(?:its extra flags? |it has more than \d+ extra flags"
           r"|its environment variables cannot be read"
           r"|[^\n]{0,64}? is never set for an agent: "
           r"|[^\n]{0,64}? has a value that cannot be passed\.)")

#: Checked in order; the first match wins. Our own wording first, because it
#: is exact, then the specific before the general -- "refusing to send an API
#: key" is not an expired login, and a 429 is not an outage.
_KINDS: tuple[tuple[str, re.Pattern], ...] = tuple(
    (kind, re.compile(pattern, re.IGNORECASE)) for kind, pattern in (
        # G1: an application agent's launch refused because this computer's
        # kernel is older than Linux 6.5 (runtime.OLD_KERNEL, our own
        # sentence after the launch's head). Before app_refused, whose
        # general sentence would not say what to do about it.
        ("old_kernel", r"\A(?:[A-Za-z]+: )?agent voice did not start it: "
                       r"this computer's linux kernel is too old\b"),
        # FXB: an application agent's launch or turn Agent Voice refused
        # (adapters.claude_code AppRefused and Refusal; codex's, gemini's,
        # the template adapters' and Antigravity's plain-string refusals).
        # First, because what follows the head can carry what the CLI
        # reported -- a version 2.1.429, a server named oauth-x -- and the
        # general patterns below would take that for a usage limit or an
        # expired login. From the start of the error only, and never the
        # extras' own sentence, which is the next kind's.
        ("app_refused", r"\A(?!" + _EXTRAS[2:] + r")(?:[A-Za-z]+: )?"
                        r"(?:agent voice (?:did not start|stopped) it\b"
                        r"|[\w-]+ cannot run an application agent\b)"),
        # Phase M17: an extra flag or variable Agent Voice never passes
        # (launch_extras.LaunchRefused, our own sentence), and only that.
        ("refused", _EXTRAS),
        # Multi-agent M10: which of the two silence limits was reached
        # (adapters.base.hung_error, our own wording).
        ("hung_task", r"stopped responding after \d+s \(the working limit, on a task\)"),
        ("hung_work", r"stopped responding after \d+s \(the working limit\)"),
        ("hung", r"stopped responding after"),
        ("start", r"could not start|exited before it could be asked|"
                  r"command not found|is not installed"),
        ("insecure", r"refusing to send an api key"),
        ("lost", r"no conversation found|session not found|"
                 r"could not find (the )?session|no such session"),
        ("too_long", r"prompt is too long|context (length|window|limit)|"
                     r"maximum context|too many tokens|input length"),
        ("credit", r"credit balance|insufficient (credit|funds|balance)|"
                   r"payment required|\b402\b|billing"),
        ("limit", r"usage limit|limit reached|hit your (\w+ )?limit|"
                  r"rate[ _-]?limit|too many requests|\b429\b|quota"),
        ("auth", r"invalid (api|x-api)[ -]?key|authenticat|unauthori[sz]ed|"
                 r"\b401\b|\b403\b|forbidden|/login|log ?in again|"
                 r"not (logged|signed) in|sign in|oauth|token (has )?expired"),
        ("overloaded", r"overloaded|\b5(00|02|03|29)\b|service unavailable|"
                       r"bad gateway|internal server error|api_error"),
        ("network", r"connection (error|refused|reset)|econn|enotfound|"
                    r"eai_again|getaddrinfo|fetch failed|socket hang up|"
                    r"name or service not known|name resolution|"
                    r"no route to host|network is unreachable|urlerror|"
                    r"timed out|etimedout"),
    ))

KINDS = tuple(kind for kind, _ in _KINDS) + ("unknown",)

#: What each kind sounds like. "{name}" is the agent, as people say it.
_SAID = {
    # FXB: "{name}" here is the application agent's own name (spoken()'s
    # `label`). Said as "stopped" when the error says Agent Voice stopped a
    # turn already under way (_APP_STOPPED), and followed by _APP_AUDITED
    # only when the caller says a line was written for it (`audited`: an
    # application agent on Claude Code, whose adapter writes one for each).
    # Said only for an application agent (`app`); anyone else's error of
    # that shape gets _NOT_APP, which claims no approval.
    "app_refused": "Agent Voice did not start {name}: it would not run as you approved it.",
    # G1: "{name}" is the application agent's own name, as for app_refused.
    "old_kernel": "Agent Voice did not start {name}: this computer's Linux kernel is too old. "
                  "Application agents need Linux 6.5 or newer.",
    "refused": "{name} was not started: one of its launch settings is never passed. "
               "Agent details, Advanced, says which.",
    "hung": "{name} stopped responding, so I stopped it.",
    "hung_work": "{name} was quiet with something it started unfinished, so I stopped it.",
    # A delegated task with nothing seen in flight (rule 3d): no step is
    # known, so none is claimed.
    "hung_task": "{name} was quiet on a task, so I stopped it.",
    "start": "{name} would not start.",
    "insecure": "{name} needs an https address before I will send it your key.",
    "lost": "{name} lost track of our conversation, so the next thing you "
            "say starts a new one.",
    "too_long": "This conversation has grown too long for {name}, so the next "
                "thing you say starts a new one.",
    "credit": "{name} has run out of credit.",
    "limit": "{name} has hit its usage limit.",
    "auth": "{name} needs you to sign in again.",
    "overloaded": "{name} is having trouble on its end. Try again in a moment.",
    "network": "{name} could not reach its service. Check your connection.",
    "unknown": "Sorry, {name} failed.",
}

_APP_STOPPED = "Agent Voice stopped {name}: it is not running as you approved it."
_APP_AUDITED = " The audit log says why."
_NOT_APP = "Agent Voice did not start {name}."
_NOT_APP_STOPPED = "Agent Voice stopped {name}."

#: How a few agents are said aloud. Anything else is capitalised.
_NAMES = {"agy": "Antigravity", "endpoint": "the endpoint", "": "the agent"}


def classify(text: str | None) -> str:
    """One of KINDS. Never any of `text` itself."""
    for kind, pattern in _KINDS:
        if text and pattern.search(text):
            return kind
    return "unknown"


def forgets_conversation(kind: str) -> bool:
    """Whether every later turn in this conversation would fail the same way."""
    return kind in ("lost", "too_long")


def _resets_at(text: str) -> str | None:
    """When a usage limit lifts, if the message says -- as a clock time only.

    Two shapes are known: "resets 3pm" / "resets at 3:30 PM" in words, and
    "usage limit reached|1731686400", an epoch. Each pattern matches only
    digits and am/pm, so nothing else the message carries can come through.
    """
    m = re.search(r"\bresets?\s+(?:at\s+)?(\d{1,2}(?::\d{2})?)\s*([ap])\.?m\b",
                  text, re.IGNORECASE)
    if m:
        # "3 PM", spaced, which a voice reads as a time; "3PM" it spells.
        return f"{m.group(1)} {m.group(2).upper()}M"
    m = re.search(r"limit reached\|(\d{10})\b", text, re.IGNORECASE)
    if m:
        return time.strftime("%-I:%M %p", time.localtime(int(m.group(1))))
    return None


def _quiet_for(text: str) -> str | None:
    """How long a stopped turn had been silent (multi-agent M10), from our
    own "stopped responding after 90s" -- digits only, so nothing else the
    message carries can come through."""
    m = re.search(r"stopped responding after (\d{1,5})s\b", text)
    if not m:
        return None
    seconds = int(m.group(1))
    if seconds >= 120 and seconds % 60 == 0:
        return f"{seconds // 60} minutes"
    return f"{seconds} seconds"


def _app_refused(name: str, text, app: bool, audited: bool) -> str:
    """The sentence for an error of the app_refused shape (FXB): started or
    stopped, from the head of Agent Voice's own words. "As you approved it"
    only for an application agent (`app`); where to read why only when a
    line was written for it (`audited`). Nothing of the error's text is
    said: the reason after the head can carry what the CLI reported."""
    stopped = isinstance(text, str) and re.match(
        r"(?:[A-Za-z]+: )?agent voice stopped it\b", text, re.IGNORECASE) is not None
    if not app:
        return (_NOT_APP_STOPPED if stopped else _NOT_APP).format(name=name)
    said = (_APP_STOPPED if stopped else _SAID["app_refused"]).format(name=name)
    return said + _APP_AUDITED if audited else said


def spoken(kind: str, agent: str | None, text: str | None = None,
           label: str | None = None, app: bool = False, audited: bool = False) -> str:
    """The sentence to say for `kind`, naming `agent` the way people do.
    `label`, when given, is the agent's own name as the person knows it,
    said as written: an application agent is named by it, not by its
    program, in the sentence for its refusal (FXB). `app`: the turn was an
    application agent's (by its spec, the caller's to know); `audited`: an
    audit line was written for its refusal (an application agent on Claude
    Code). Both only change the app_refused sentence."""
    name = _NAMES.get(agent or "") or (agent or "").capitalize()
    if kind == "app_refused":
        return _app_refused(label or name, text, app, audited and app)
    if kind == "old_kernel":
        return _SAID["old_kernel"].format(name=label or name)
    said = _SAID.get(kind, _SAID["unknown"]).format(name=name)
    said = said[0].upper() + said[1:]       # "the endpoint" opening a sentence
    if kind in ("hung", "hung_work", "hung_task") and text:
        quiet = _quiet_for(text)
        if quiet:
            said = said.replace("stopped responding,", f"said nothing for {quiet},") \
                       .replace("was quiet ", f"was quiet for {quiet} ", 1)
    if kind == "limit" and text:
        when = _resets_at(text)
        if when:
            said += f" It resets at {when}."
    return said
