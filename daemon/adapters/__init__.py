"""Backend selection.

Omarchy already answers "which agent" -- one line in
~/.config/omarchy/defaults/agent, set by `omarchy default agent <name>`, and
every agent Omarchy knows is spelled there. Reading it means switching agents at the
desktop level switches the voice too, with nothing to configure twice.
"""
from __future__ import annotations

import importlib
import inspect
from pathlib import Path

DEFAULT_AGENT_FILE = Path.home() / ".config/omarchy/defaults/agent"

# --- loaded when first asked for (PEP 562) -------------------------------------
#
# Importing any one adapter module (`adapters.claude_code`) runs this file
# first. It used to import every adapter, and with the endpoint adapter
# urllib and http.client, about 44 ms; the permission hook pays that on
# every tool call when it reads Claude Code's tool mapping (E3b). So the
# names below are loaded the first time something asks for one, through
# the module's __getattr__, and kept: `adapters.X`, `from adapters import X`
# and `monkeypatch.setattr(adapters, "X", ...)` all work as before. Code in
# this file reads them through `from . import X`, which goes through the
# same __getattr__ (a bare global would not).

#: name -> (submodule, attribute in it)
_LAZY = {
    "Adapter": (".base", "Adapter"),
    "Chunk": (".base", "Chunk"),
    "sentences": (".base", "sentences"),
    "speech_safe": (".base", "speech_safe"),
    "CLI_TEMPLATES": (".cli_agent", "TEMPLATES"),
    "CliAgent": (".cli_agent", "CliAgent"),
    "Antigravity": (".antigravity", "Antigravity"),
    "ClaudeCode": (".claude_code", "ClaudeCode"),
    "Codex": (".codex", "Codex"),
    "Gemini": (".gemini", "Gemini"),
    "OpenAICompatible": (".openai_compat", "OpenAICompatible"),
}
#: The adapter modules, so `adapters.codex` is there without importing it
#: by name first, as it was when this file imported all of them.
_SUBMODULES = ("antigravity", "base", "claude_code", "cli_agent", "codex", "gemini",
               "listed_models", "openai_compat")


def _registry() -> dict:
    from . import Antigravity, ClaudeCode, Codex, Gemini
    # Omarchy's spelling -> our adapter, for the four that have a module of
    # their own. How far each was verified is in its docstring; claude,
    # codex, gemini and agy have all answered a live turn.
    #
    # "agy" is not one of Omarchy's own agent names -- `omarchy default
    # agent` has a hardcoded list and Antigravity is not on it yet -- so
    # selecting it means writing the defaults file directly until that
    # changes. Google is migrating every individual Gemini CLI user here, so
    # it is a question of when.
    return {
        "claude": ClaudeCode,
        "codex": Codex,
        "gemini": Gemini,
        "agy": Antigravity,
        "antigravity": Antigravity,
        "antigravity-cli": Antigravity,
    }


def _clean_url():
    try:
        from endpoints import clean_url
    except ImportError:                 # pragma: no cover - imported as a package
        from ..endpoints import clean_url
    return clean_url


def __getattr__(name: str):
    if name == "REGISTRY":
        value = _registry()
    elif name == "clean_url":
        value = _clean_url()
    elif name in _LAZY:
        module, attr = _LAZY[name]
        value = getattr(importlib.import_module(module, __name__), attr)
    elif name in _SUBMODULES:
        return importlib.import_module("." + name, __name__)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    # Kept, so it is loaded once and the same object every time after (a
    # name already set -- by a test, say -- is never replaced).
    return globals().setdefault(name, value)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY) | set(_SUBMODULES) | {"REGISTRY", "clean_url"})

def omarchy_default() -> str | None:
    """Whatever `omarchy default agent` would print, or None when unset."""
    try:
        value = DEFAULT_AGENT_FILE.read_text().strip()
    except OSError:
        return None
    return value or None


def main_program(setting: str | None) -> str | None:
    """The main agent's program: `setting` when it names one this project can
    run, else Omarchy's default. An unknown name falls back rather than
    leaving the main agent with nothing."""
    from . import CLI_TEMPLATES, REGISTRY
    want = (setting or "").strip()
    if want in REGISTRY or want in CLI_TEMPLATES:
        return want
    return omarchy_default()


def load(name: str | None = None, level: str | None = None,
         endpoint: dict | None = None, model: str | None = None,
         effort: str | None = None, instructions: str = "",
         caller: str | None = None, fingerprint: str | None = None,
         **kwargs) -> Adapter | None:
    """Build the adapter for `name`, or for Omarchy's default when omitted.

    Returns None when the agent is unset, unknown, or installed-but-unusable
    (an unauthenticated CLI counts as unusable -- better to fall back to echo
    than to narrate an auth error once per sentence).

    `caller` and `fingerprint` are given only for an application agent (E2a,
    G1 item 9): who asked for the process (the person's word or an agent
    id) and the approval it is launched under. Every adapter is handed them
    (`Adapter.caller`, `Adapter.app_fingerprint`), set before anything can
    start a process; what each backend can do with them is its APP_SUPPORT
    table's to say.
    """
    from . import CLI_TEMPLATES, REGISTRY, CliAgent, OpenAICompatible, clean_url
    # A configured endpoint wins over the desktop's agent, because setting
    # one is a deliberate act and there is nowhere else to express it: Omarchy
    # has no entry for "the model on my other machine".
    if endpoint and endpoint.get("url") and endpoint.get("model"):
        extra = {}
        if endpoint.get("history_turns") is not None:
            extra["history_turns"] = endpoint["history_turns"]
        if endpoint.get("timeout_s"):
            extra["timeout"] = endpoint["timeout_s"]
        adapter = OpenAICompatible(
            # Tidied here as well as on the page, so a URL typed into
            # `omarchy bar set` gets the same forgiveness.
            base_url=clean_url(endpoint["url"]) or endpoint["url"],
            model=endpoint["model"],
            api_key=endpoint.get("key") or None,
            is_agent=bool(endpoint.get("is_agent")),
            spoken=kwargs.get("spoken", True), **extra)
        adapter.instructions = instructions or ""
        _hand_caller(adapter, caller, fingerprint)
        return adapter if adapter.available() else None

    agent = name or omarchy_default()
    if not agent:
        return None

    def finish(adapter: Adapter) -> Adapter | None:
        # Applied after construction so every adapter takes the same call,
        # whether or not it can do anything with the level -- but only when
        # the backend says it can honour it. A level stored before a backend
        # withdrew support for it must not keep taking effect: agy dropped
        # "edits" once it turned out not to confine writes to the project,
        # and a stale value would otherwise have gone on selecting the very
        # mode that was withdrawn.
        if level and level in getattr(adapter, "levels", ()):
            adapter.level = level
        adapter.instructions = instructions or ""
        _hand_caller(adapter, caller, fingerprint)
        return adapter if adapter.available() else None

    cls = REGISTRY.get(agent)
    if cls is not None:
        # Only the adapters that take a model are given one; the shared
        # plain-stdout adapter below has no way to pass it on, and the panel
        # hides the field for those (see takes_model).
        if model and takes_model(cls):
            kwargs["model"] = model
        # Handed over even when this model cannot use it: the adapter decides
        # at spawn time, because which model is in force (its own default
        # included) is something only it can read.
        if effort and takes_effort(cls):
            kwargs["effort"] = effort
        # Only the adapters that guard through our own hook need to know
        # which extra agent they are; the rest are given their level directly.
        if not _accepts(cls, "named"):
            kwargs.pop("named", None)
        return finish(cls(**kwargs))

    # The remaining nine Omarchy agents share one plain-stdout adapter.
    if agent in CLI_TEMPLATES:
        return finish(CliAgent(agent, **kwargs))

    return None


def _hand_caller(adapter: Adapter, caller: str | None, fingerprint: str | None) -> None:
    """An application agent's two guard words onto `adapter` (E2a). Only
    strings are kept; anything else is "", which the guard reads as no
    caller -- and an application agent with no caller is denied every tool,
    never treated as a voice agent."""
    adapter.caller = caller if isinstance(caller, str) else ""
    adapter.app_fingerprint = fingerprint if isinstance(fingerprint, str) else ""


def _accepts(adapter, parameter: str) -> bool:
    if adapter is None:
        return False
    from . import Adapter, OpenAICompatible
    cls = adapter if isinstance(adapter, type) else type(adapter)
    if not issubclass(cls, Adapter) or issubclass(cls, OpenAICompatible):
        return False                  # an endpoint's model is its own setting
    try:
        return parameter in inspect.signature(cls.__init__).parameters
    except (TypeError, ValueError):
        return False


def model_lists() -> dict[str, list[dict]]:
    """{program: [{value, label}, ...]} for every program that lists its
    own models. Never raises: a list is a convenience, not a requirement."""
    from . import REGISTRY
    out = {}
    for name, cls in REGISTRY.items():
        try:
            listed = cls.models()
        except Exception:
            continue
        if listed:
            out[name] = listed
    return out


def takes_model(adapter) -> bool:
    """Whether this adapter class, or instance, can be told which model."""
    return _accepts(adapter, "model")


def takes_effort(adapter) -> bool:
    """Whether this adapter class, or instance, can be told an effort level.

    Whether the level then *means* anything depends on the model as well;
    that is the adapter's own efforts().
    """
    return _accepts(adapter, "effort")


def explain(name: str | None = None) -> str:
    """Why there is no adapter for `name`, in words worth putting on screen.

    `load()` answers None for four different reasons -- unset, unknown,
    missing, unauthenticated -- and a voice assistant that quietly starts
    echoing instead of answering looks broken rather than unconfigured. The
    likeliest cause today is that Google withdrew the Gemini login in June
    2026, which nobody would deduce from silence.
    """
    agent = name or omarchy_default()
    if not agent:
        return "no agent chosen — run: omarchy default agent claude"
    try:
        from . import CLI_TEMPLATES, REGISTRY, CliAgent
        cls = REGISTRY.get(agent)
        adapter = cls() if cls is not None else (
            CliAgent(agent) if agent in CLI_TEMPLATES else None)
        if adapter is None:
            return f"{agent} is not an agent this knows about"
        # Asked about a backend that is actually fine, say nothing rather than
        # inventing a fault: this is also called to check, not only to explain.
        return "" if adapter.available() else adapter.why_unavailable()
    except Exception:
        return f"{agent} is unavailable"


def supported() -> dict[str, str]:
    """Every agent this can drive, and how well its protocol is known.

    "observed" means a real turn was watched and its output recorded in a
    test; the rest is read off a --help page. Not used by the daemon -- it is
    here for the tests and for anyone asking what has actually been tried.
    """
    from . import CLI_TEMPLATES
    out = {"claude": "observed", "codex": "observed", "gemini": "observed",
           "agy": "observed", "endpoint": "observed (wire format is public)"}
    for agent, (_, verified) in CLI_TEMPLATES.items():
        # The shared-template agents that were never run are gone -- see the
        # note above TEMPLATES -- so "verified" here now means the same thing
        # it means above: a real turn was watched.
        out.setdefault(agent, "observed (shared text stream)" if verified
                       else "UNVERIFIED")
    return out


__all__ = ["Adapter", "Antigravity", "Chunk", "ClaudeCode", "CliAgent",
           "Codex", "Gemini", "OpenAICompatible", "load", "omarchy_default",
           "sentences", "speech_safe", "supported", "takes_effort", "takes_model",
           "REGISTRY",
           "CLI_TEMPLATES"]
