.pragma library

// Each agent's own colour (phase M18: chat bubbles; multi-agent M2: the
// readout's cards), made from the theme's accent so it follows the theme:
// the main agent has the accent itself, every other agent the accent turned
// round the colour wheel by a step its id picks -- by the id, not its place
// in the list, so an agent keeps its colour when another is added or
// removed. A grey accent is given enough colour to tell agents apart.
//
// One function for both surfaces, so a chat bubble and a card cannot drift
// apart: Settings.agentTint() and ui/HudCard both call this.
//
//   AgentTint.agentTint("sora", Commons.Color.accent)
function agentTint(id, accent) {
  id = String(id || "main")
  if (id === "main") return accent
  var h = 0
  for (var i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) % 9973
  var hue = accent.hslHue < 0 ? 0 : accent.hslHue
  return Qt.hsla((hue + (1 + h % 5) / 6) % 1,
                 Math.max(accent.hslSaturation, 0.45),
                 Math.min(0.7, Math.max(0.4, accent.hslLightness)), 1)
}
