.pragma library

// The main agent's default name (walkthrough plan W3, decided 2026-12-06):
// a fresh install's main agent is named after the program that answers,
// read when setup finishes. Only a default:
//
//   - a name the person has typed is never replaced, so nothing happens
//     unless the name is still empty;
//   - nothing renames it later: this runs when setup finishes and nowhere
//     else, so changing the program afterwards leaves the name alone;
//   - the wake phrase follows ("hey claude") only for a name whose wake
//     accuracy was measured and passed, written in bench/FINDINGS.md §61
//     (bench/wake_names.py), and only while the phrase is still the
//     default one. Every other name keeps "hey computer".

var NAMES = {
  claude: "Claude",
  codex: "Codex",
  gemini: "Gemini",
  copilot: "Copilot",
  agy: "Antigravity"
};

// Programs whose name passed as a wake phrase on the engines a fresh
// install uses (FINDINGS §61). Kept equal to that section by
// tests/test_default_name.py.
// BEGIN PHRASE_FOLLOWS
var PHRASE_FOLLOWS = [];
// END PHRASE_FOLLOWS

// What finishing setup writes, as {key: value}; empty when it writes
// nothing. `st` is what the overlay knows:
//   program        mainProgram, "" for Omarchy's default
//   defaultAgent   what `omarchy default agent` says
//   endpoint       whether the main agent runs on an endpoint
//   nameSet        mainName differs from its default (someone wrote it)
//   phraseSet      phrase differs from its default
function defaults(st) {
  if (!st || st.endpoint === true || st.nameSet === true) return {}
  var program = String(st.program || "") || String(st.defaultAgent || "")
  if (!NAMES.hasOwnProperty(program)) return {}
  var out = { mainName: NAMES[program] }
  if (st.phraseSet !== true && PHRASE_FOLLOWS.indexOf(program) >= 0)
    out.phrase = "hey " + NAMES[program].toLowerCase()
  return out
}
