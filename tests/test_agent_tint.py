"""An agent's colour must be readable on the surface it is drawn on.

ui/AgentTint.js turns the theme's accent round the colour wheel by a step an
agent's id picks, and a card writes the agent's name and its mark captions
in that colour, at caption size. M2's review measured flexoki-light's accent
on its fourth and fifth steps at 2.8:1 and 2.9:1 against the card's
background -- M0's fixture ids only ever landed on the first three, so no
screenshot showed it. So: every step, every theme Omarchy ships, at least
4.5:1 (WCAG AA for small text).

The rule is reproduced here in the standard library, so the check runs on
the bare runner, and the JavaScript itself is run in node and asserted
equal to the reproduction wherever node exists (CLAUDE.md: the frame_db
pattern) -- which the `full` job guarantees is somewhere.
"""
from __future__ import annotations

import colorsys
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TINT = ROOT / "ui" / "AgentTint.js"
AA = 4.5

# Each theme Omarchy ships (/usr/share/omarchy/themes/*/colors.toml): its
# accent (or color4) and its background, which is tooltip.background and
# menu.background unless a theme says otherwise (none does).
THEMES = {
    "anduril-bluechip": ("#3d7bff", "#0a0b0c"), "catppuccin": ("#89b4fa", "#1e1e2e"),
    "catppuccin-latte": ("#1e66f5", "#eff1f5"), "ethereal": ("#7d82d9", "#060b1e"),
    "everforest": ("#7fbbb3", "#2d353b"), "flexoki-light": ("#205ea6", "#fffcf0"),
    "gruvbox": ("#7daea3", "#282828"), "hackerman": ("#82fb9c", "#0b0c16"),
    "jade-horse": ("#8bcbb1", "#142620"), "kanagawa": ("#dcd7ba", "#1f1f28"),
    "last-horizon": ("#b59790", "#0c0b0c"), "lumon": ("#8bc9eb", "#16242d"),
    "lupine": ("#3264eb", "#fafafa"), "matte-black": ("#e68e0d", "#121212"),
    "miasma": ("#78824b", "#222222"), "nord": ("#81a1c1", "#2e3440"),
    "retro-82": ("#faa968", "#05182e"), "ristretto": ("#f38d70", "#2c2525"),
    "rose-pine": ("#56949f", "#faf4ed"), "solitude": ("#798186", "#101315"),
    "starship": ("#ff9f0a", "#1c1c1e"), "tokyo-night": ("#7aa2f7", "#1a1b26"),
    "vantablack": ("#8d8d8d", "#000000"), "white": ("#6e6e6e", "#ffffff"),
    # And the corners nobody ships yet: an accent that is the background's
    # own lightness, either way.
    "dark-on-dark": ("#202030", "#101018"), "pale-on-light": ("#f0f0ff", "#fafafa"),
}
STEPS = 7
MIN_CONTRAST = 4.6


def rgb(hexa: str) -> tuple[float, float, float]:
    return tuple(int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5))


def linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(c) -> float:
    r, g, b = c
    return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)


def ratio(a, b) -> float:
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def qt_hsl(c):
    """QColor's hslHue/hslSaturation/hslLightness as fractions; hue -1 for a grey."""
    h, l, s = colorsys.rgb_to_hls(*c)
    return (-1.0 if s == 0 else h), s, l


def step_of(agent_id: str) -> int:
    """0 for the main agent, else 1..STEPS, as the JavaScript hashes it."""
    if agent_id == "main":
        return 0
    h = 0
    for ch in agent_id:
        h = (h * 31 + ord(ch)) % 9973
    return 1 + h % STEPS


def tint(step: int, accent, background):
    """The rule in ui/AgentTint.js, step by step."""
    hue, sat, light = qt_hsl(accent)
    hue = 0.0 if hue < 0 else hue
    if step:
        hue = (hue + step / (STEPS + 1)) % 1
        sat = max(sat, 0.45)
        light = min(0.7, max(0.4, light))
    bg = background
    to_white = ratio((1, 1, 1), bg) >= ratio((0, 0, 0), bg)
    moved = False
    for _ in range(100):
        c = colorsys.hls_to_rgb(hue, light, sat)
        if ratio(c, bg) >= MIN_CONTRAST:
            break
        nxt = min(1.0, max(0.0, light + (0.01 if to_white else -0.01)))
        if nxt == light:
            break
        light, moved = nxt, True
    if step == 0 and not moved:
        return accent
    return colorsys.hls_to_rgb(hue, light, sat)


# One id landing on each step, found by the hash itself.
NAMES = ["main", "sora", "hazel", "juno", "wren", "atlas", "sage", "guide", "nova", "kai", "ivy",
         "theo", "luna", "orin", "piper", "remy", "tess", "vale", "zed", "milo", "ash", "bea"]
BY_STEP = {}
for _n in NAMES:
    BY_STEP.setdefault(step_of(_n), _n)


def test_some_id_lands_on_every_step():
    assert sorted(BY_STEP) == list(range(STEPS + 1)), BY_STEP


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_every_step_reads_on_every_theme(theme):
    accent, background = (rgb(x) for x in THEMES[theme])
    low = {step: round(ratio(tint(step, accent, background), background), 2) for step in range(STEPS + 1)}
    assert min(low.values()) >= AA, (theme, low)


def test_the_main_agent_keeps_the_accent_when_it_reads():
    accent, background = (rgb(x) for x in THEMES["tokyo-night"])
    assert tint(0, accent, background) == accent


def test_neighbouring_agents_in_the_mockups_differ():
    """Sora and Juno were both purple under five steps."""
    assert len({step_of(n) for n in ("sora", "hazel", "juno")}) == 3


# --- the JavaScript itself -----------------------------------------------------------

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed, so AgentTint.js cannot be run")


def run_tint(cases):
    src = TINT.read_text().replace(".pragma library", "", 1)
    script = src + f"""
var Qt = {{ rgba: function(r, g, b, a) {{ return [r, g, b] }} }};
function colour(c) {{
  var h = c[3], out = [c[0], c[1], c[2]];
  out.r = c[0]; out.g = c[1]; out.b = c[2];
  out.hslHue = c[3]; out.hslSaturation = c[4]; out.hslLightness = c[5];
  return out;
}}
var cases = {json.dumps(cases)};
process.stdout.write(JSON.stringify(cases.map(function(k) {{
  var t = agentTint(k[0], colour(k[1]), colour(k[2]));
  return [t[0], t[1], t[2]];
}})));
"""
    out = subprocess.run([NODE], input=script, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_the_javascript_is_the_rule_tested_above():
    cases, want = [], []
    for accent_hex, background_hex in THEMES.values():
        accent, background = rgb(accent_hex), rgb(background_hex)
        for step, name in sorted(BY_STEP.items()):
            cases.append([name, [*accent, *qt_hsl(accent)], [*background, *qt_hsl(background)]])
            want.append((tint(step, accent, background), background))
    got = run_tint(cases)
    for (name, *_), g, (w, background) in zip(cases, got, want):
        assert g == pytest.approx(list(w), abs=1e-9), name
        assert ratio(g, background) >= AA, name


def test_both_surfaces_pass_the_background_they_draw_on():
    card = (ROOT / "ui" / "HudCard.qml").read_text()
    assert "AgentTint.agentTint(agentId, Commons.Color.accent, Commons.Color.tooltip.background)" in card
    assert "color: Commons.Color.tooltip.background" in card
    settings = (ROOT / "Settings.qml").read_text()
    assert "return AgentTint.agentTint(id, accent, background)" in settings


@needs_node
def test_primary_buttons_and_slider_selections_read_on_the_theme_accent():
    button = (ROOT / "ui" / "AppButton.qml").read_text()
    slider = (ROOT / "ui" / "parts" / "SliderPart.qml").read_text()
    ink = re.search(r"^  foreground: (.*)$", button, re.M).group(1)
    selection = re.search(r"^        selectedTextColor: (.*)$", slider, re.M).group(1)
    pairs = [[rgb(accent), rgb(background)] for accent, background in THEMES.values()]
    src = TINT.read_text().removeprefix(".pragma library") + f"""
var Qt = {{rgba: function(r, g, b) {{ return {{r: r, g: g, b: b}}; }}}};
var AgentTint = {{readableInk: readableInk}};
var pairs = {json.dumps(pairs)};
console.log(JSON.stringify(pairs.map(function(pair) {{
  var tint = Qt.rgba(...pair[0]), ground = Qt.rgba(...pair[1]);
  var Commons = {{Color: {{background: ground}}}};
  var button = {{accent: tint}}, selectionColor = tint, primary = true;
  return [{ink}, {selection}].map(function(c) {{ return [c.r, c.g, c.b]; }});
}})));
"""
    out = subprocess.run([NODE], input=src, capture_output=True, text=True, timeout=30, check=True)
    for theme, (fill, _), colors in zip(THEMES, pairs, json.loads(out.stdout)):
        assert min(ratio(color, fill) for color in colors) >= AA, theme
