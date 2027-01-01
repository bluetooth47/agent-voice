.pragma library

// Each agent's own colour (phase M18: chat bubbles; multi-agent M2: the
// readout's cards), made from the theme's accent so it follows the theme:
// the main agent has the accent itself, every other agent the accent turned
// round the colour wheel by a step its id picks -- by the id, not its place
// in the list, so an agent keeps its colour when another is added or
// removed. Seven steps, an eighth of the wheel apart, so neighbours repeat
// less than with the five the chats began with. A grey accent is given
// enough colour to tell agents apart.
//
// Then readable: given the surface it is drawn on, the lightness moves away
// from that surface until the colour reaches MIN_CONTRAST against it (WCAG's
// 4.5:1 for small text, with a margin), because a card's name and its mark
// captions are written in it. Found in M2's review: flexoki-light's accent
// turned to its fourth and fifth steps gave 2.8:1 and 2.9:1 on the light
// background. The main agent keeps the accent exactly when it already reads.
//
// One function for both surfaces, so a chat bubble and a card cannot drift
// apart: Settings.agentTint() and ui/HudCard both call this, each with the
// surface it draws on. tests/test_agent_tint.py runs it in node.
//
//   AgentTint.agentTint("sora", Commons.Color.accent, Commons.Color.tooltip.background)

var MIN_CONTRAST = 4.6
var HUE_STEPS = 7

function _linear(c) {
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4)
}

// WCAG relative luminance of an sRGB colour, channels 0..1.
function luminance(r, g, b) {
  return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)
}

// WCAG contrast ratio of two luminances.
function contrast(a, b) {
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
}

function readable(color, background, foreground) {
  if (color.a < 1) return color
  var ground = luminance(background.r, background.g, background.b)
  for (var k = 0; k <= 1; k += 0.2) {
    var r = color.r + (foreground.r - color.r) * k
    var g = color.g + (foreground.g - color.g) * k
    var b = color.b + (foreground.b - color.b) * k
    if (contrast(luminance(r, g, b), ground) >= 5) return Qt.rgba(r, g, b, 1)
  }
  return foreground
}

function readableInk(fill, preferred) {
  var ground = luminance(fill.r, fill.g, fill.b)
  if (contrast(ground, luminance(preferred.r, preferred.g, preferred.b)) >= MIN_CONTRAST)
    return preferred
  var ink = contrast(ground, 1) >= contrast(ground, 0) ? 1 : 0
  return Qt.rgba(ink, ink, ink, 1)
}

function _hue(p, q, t) {
  if (t < 0) t += 1
  if (t > 1) t -= 1
  if (t < 1 / 6) return p + (q - p) * 6 * t
  if (t < 1 / 2) return q
  if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6
  return p
}

// HSL (each 0..1) to [r, g, b], as Qt.hsla converts it.
function hslToRgb(h, s, l) {
  if (s <= 0) return [l, l, l]
  var q = l < 0.5 ? l * (1 + s) : l + s - l * s
  var p = 2 * l - q
  return [_hue(p, q, h + 1 / 3), _hue(p, q, h), _hue(p, q, h - 1 / 3)]
}

function agentTint(id, accent, background) {
  id = String(id || "main")
  var hue = accent.hslHue < 0 ? 0 : accent.hslHue
  var sat = Math.max(0, accent.hslSaturation)
  var light = accent.hslLightness
  if (id !== "main") {
    var h = 0
    for (var i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) % 9973
    hue = (hue + (1 + h % HUE_STEPS) / (HUE_STEPS + 1)) % 1
    sat = Math.max(sat, 0.45)
    light = Math.min(0.7, Math.max(0.4, light))
  }
  var moved = false
  if (background !== undefined && background !== null) {
    var bg = luminance(background.r, background.g, background.b)
    // Towards white on a dark surface, towards black on a light one.
    var step = contrast(1, bg) >= contrast(0, bg) ? 0.01 : -0.01
    for (var n = 0; n < 100; n++) {
      var c = hslToRgb(hue, sat, light)
      if (contrast(luminance(c[0], c[1], c[2]), bg) >= MIN_CONTRAST) break
      var next = Math.min(1, Math.max(0, light + step))
      if (next === light) break
      light = next
      moved = true
    }
  }
  if (id === "main" && !moved) return accent
  var rgb = hslToRgb(hue, sat, light)
  return Qt.rgba(rgb[0], rgb[1], rgb[2], 1)
}
