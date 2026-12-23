"""Run the bar popup's application-agent code (EP) in node, as Panel.qml has it.

The functions and binding expressions are lifted out of Panel.qml as they
stand, nothing re-typed, over a `voice` object whose bindings are getters (a
QML binding is current whenever it is read) and whose onPickableKeysChanged
runs whenever pickableKeys changes, as QML runs it. Only the Process is a
stub: `typer` records each argv it is started with and what it is handed on
stdin. The idea and its shape are the EP adversarial reviewer's harness.
"""
from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
from pathlib import Path

from qml_scan import scan

ROOT = Path(__file__).resolve().parent.parent
PANEL = ROOT / "Panel.qml"
NODE = shutil.which("node")

FUNCS = ["appAgentsFrom", "pickAgent", "isApp", "appTypingOff", "appEntry", "labelFor", "sendTyped",
         "sendNextTyped", "chipStop", "toggleAppsFold", "crewEntry", "agentId", "cleanLabel",
         "agentLabel", "capitalised", "activate", "readAppState", "probeSaid", "appRunEnded",
         "stateWritten", "listenNote"]
BINDINGS = ["agentKeys", "appAgents", "appKeys", "pickableKeys", "typingRefused", "appsFold",
            "appShown", "typeTargetLabel"]


@functools.lru_cache(maxsize=4)
def _scanned(text: str):
    return scan(PANEL)


def _scan():
    """Panel.qml scanned once per content (a mutation run rewrites it)."""
    return _scanned(PANEL.read_text())


def function(name: str) -> str:
    """`function NAME(...) { ... }` at the widget's own level, whole."""
    s = _scan()
    m = re.search(r"^  function " + re.escape(name) + r"\(", s.clean, re.M)
    assert m, f"Panel.qml has no function {name}"
    brace = s.clean.index("{", m.start())
    return s.src[m.start():s.closes[brace] + 1].strip()


def binding(name: str) -> str:
    """`readonly property T NAME: EXPR` as a JS expression (a block binding
    becomes a function called at once)."""
    s = _scan()
    m = re.search(r"^  readonly property \w+ " + re.escape(name) + r":\s*", s.clean, re.M)
    assert m, f"Panel.qml has no binding {name}"
    if s.clean[m.end()] == "{":
        end = s.closes[m.end()]
        return "(function(){" + s.src[m.end() + 1:end] + "})()"
    lines = s.src[m.end():].split("\n")
    out = [lines[0]]
    for ln in lines[1:]:
        if re.match(r"^  \S", ln) or not ln.strip():
            break
        out.append(ln)
    return "(" + re.sub(r"//[^\n\"]*$", "", "\n".join(out), flags=re.M) + ")"


def handler(name: str) -> str:
    m = re.search(r"^  " + re.escape(name) + r":\s*(.*)$", PANEL.read_text(), re.M)
    assert m, name
    return m.group(1)


def prelude() -> str:
    return _prelude(PANEL.read_text())


@functools.lru_cache(maxsize=4)
def _prelude(text: str) -> str:
    parts = ["var voice = {};",
             "var typer = { pending: '', command: [], started: [] };",
             """Object.assign(voice, {
  typeTarget: "", appPublished: [], appTyping: "", appTypingOk: [], serviceActive: true,
  appSeenRun: -1, appStaleRun: -1, crew: [], agentStops: {}, typedQueue: [], note: "",
  appsUnfolded: false, cursorActive: false, cursorName: "", mainLabel: "Main",
  hudCards: [], opened: true, engineInstalled: true,
});"""]
    for f in FUNCS:
        body = function(f)
        parts.append(f"voice.{f} = ({body[body.index('function'):]});")
        # A bare name in a QML function resolves to the component's own.
        parts.append(f"function {f}() {{ return voice.{f}.apply(voice, arguments); }}")
    for b in BINDINGS:
        parts.append(f"Object.defineProperty(voice, {json.dumps(b)}, "
                     f"{{ get: function() {{ return {binding(b)}; }} }});")
    parts.append(f"""
var _lastPick = JSON.stringify(voice.pickableKeys);
function settle() {{
  var now = JSON.stringify(voice.pickableKeys);
  if (now !== _lastPick) {{
    _lastPick = now;
    with (voice) {{ {handler('onPickableKeysChanged')} }}
  }}
}}
var _running = false;
Object.defineProperty(typer, "running", {{
  get: function() {{ return _running; }},
  set: function(v) {{
    if (v && !_running) {{ typer.started.push({{ argv: typer.command.slice(), stdin: typer.pending + "\\n" }}); typer.pending = ""; }}
    _running = v;
  }}
}});
function exitTyper() {{ _running = false; voice.sendNextTyped(); settle(); }}
// A payload as the state reader takes it (onLoaded: JSON.parse, then this).
function read(d) {{ voice.readAppState(d); settle(); }}
function probe(on) {{ voice.probeSaid(on); settle(); }}
function written() {{ voice.stateWritten(); settle(); }}
function setProp(k, v) {{ voice[k] = v; settle(); }}
function pick(k) {{ voice.pickAgent(k); settle(); }}
function type(t) {{ var r = voice.sendTyped(t); settle(); return r; }}
function sentTo() {{ return typer.started.map(function(s) {{ return s.argv[2]; }}); }}
""")
    return "\n".join(parts)


def run(script: str):
    """Run `script` after the prelude; it ends by assigning `result`, which
    comes back JSON-decoded."""
    code = prelude() + "\nvar result = null;\n" + script + \
        "\nprocess.stdout.write(JSON.stringify(result));\n"
    out = subprocess.run([NODE], input=code, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout)
