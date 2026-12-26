"""Installing without openWakeWord has to be a real choice, not a broken one.

install.sh does not install it unless asked for with --oww -- the engine
default is Vosk, and openWakeWord is another 154MB on top of a 750MB install.
So both the daemon and the settings page have to behave when it is absent.

The daemon's half already worked: choosing openWakeWord without it falls back
to Vosk. What did not was the settings page, which had no idea whether the
package existed. It offered the engine, and on selecting it went on showing an
openWakeWord model picker, detection threshold and verifier status while Vosk
was the thing listening.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
from qml_sources import overlay, page

SETTINGS = overlay()
LISTENING = page("Listening")


def test_the_daemon_falls_back_rather_than_dying():
    """A missing package raises ImportError from the constructor, which is an
    Exception, so the existing handler catches it and selects Vosk."""
    src = (ROOT / "daemon" / "wake_listen.py").read_text()
    branch = src[src.index('if engine == "openwakeword":'):]
    branch = branch[:branch.index("self._reset_wake()")]
    assert "except Exception" in branch
    assert 'self.engine = "vosk"' in branch, "must select the engine it fell back to"


def test_the_engine_default_does_not_require_the_optional_package():
    """Otherwise --no-oww installs something that cannot start."""
    import sys
    sys.path.insert(0, str(ROOT / "daemon"))
    from runtime import DEFAULTS
    assert DEFAULTS["engine"] == "vosk"

    import json
    manifest = json.loads((ROOT / "manifest.json").read_text())
    assert manifest["barWidget"]["defaults"]["engine"] == "vosk", \
        "the manifest default must agree, or the widget and daemon disagree"


def test_settings_knows_whether_openwakeword_is_installed():
    assert "owwAvailable" in SETTINGS
    assert "site-packages/openwakeword" in SETTINGS, "must probe for the package"
    assert "scanOww.running = true" in SETTINGS, "the probe has to actually run"


def test_engine_specific_controls_follow_what_is_running_not_what_is_set():
    """`usingOww` is the setting; `owwLive` is the setting and the package.

    Keying the controls off the setting alone described an engine that was not
    running. Nothing engine-specific may use the bare setting for visibility.
    """
    assert "readonly property bool owwLive: usingOww && owwAvailable" in SETTINGS

    # The one legitimate use of the bare setting is the banner about having
    # selected an engine that is not installed -- that state is exactly "set
    # but not live". Anything else keying off the setting is describing an
    # engine that may not be running.
    bare = [l.strip() for l in SETTINGS.splitlines()
            if re.match(r"visible: !?(root|page\.s)\.usingOww\s*$", l.strip())]
    assert bare == [], bare
    # Both phrase pickers, both detection knobs, the training box, the
    # verifier switch and the verifier card all follow what is running.
    assert LISTENING.count("page.s.owwLive") >= 7


def test_the_not_installed_state_is_visible_somewhere():
    """It used to have no representation at all: the page looked identical to a
    working openWakeWord install while Vosk answered."""
    assert "visible: page.s.usingOww && !page.s.owwAvailable" in LISTENING
    assert "openWakeWord is not installed" in LISTENING
    # And the Overview lists it among the things that need fixing.
    problems = SETTINGS[SETTINGS.index("readonly property var problems:"):]
    problems = problems[:problems.index("\n  }")]
    assert "usingOww && !owwAvailable" in problems


def test_nothing_offers_to_switch_to_an_engine_that_is_not_there():
    """Switching to a missing engine changes nothing a user can see -- the
    daemon falls back again -- so the offer must be to install it."""
    # Since master plan M23 the verifier card lives in openWakeWord's own
    # block, drawn only while openWakeWord is listening, so it never offers
    # an engine switch at all: the engine choice above it installs.
    block = LISTENING[LISTENING.index('objectName: "owwBlock"'):]
    assert block.index("visible: page.s.owwLive") < block.index("StatusCard {")
    assert "Switch to openWakeWord to enable this" not in LISTENING
    # Choosing the engine now starts the install itself, so the button is the
    # way back from a download that did not finish rather than the way in.
    assert "Try installing openWakeWord again" in LISTENING
    engine = LISTENING[LISTENING.index("options: page.s.engineOptions"):]
    engine = engine[:engine.index("\n      }")]
    assert "page.s.fetchNow" in engine, "selecting the engine must fetch it"
    # The verifier button's own route there.
    train = SETTINGS[SETTINGS.index("function trainVerifier()"):]
    train = train[:train.index("\n  }")]
    assert train.index("owwAvailable") < train.index("usingOww"), \
        "a missing package is sent to the installer before any engine switch"


def test_the_installer_is_called_with_flags_it_accepts():
    """install.sh rejects an unknown option with exit 2, and the first draft of
    this passed a --no-voice-change that does not exist."""
    accepted = set()
    # `--name)` for a switch, `--name=*)` for one that takes a value.
    for m in re.finditer(r"^\s*--([a-z-]+)(?:=\*)?(?:\|--?([a-z-]+))*\)",
                         (ROOT / "install.sh").read_text(), re.M):
        accepted.update(g for g in m.groups() if g)
    assert "oww" in accepted, f"parsed flags look wrong: {accepted}"

    for call in re.findall(r"/install\.sh([^\"']*)", SETTINGS):
        for flag in re.findall(r"--([a-z-]+)=?", call):
            assert flag in accepted, f"install.sh does not accept --{flag}"


def test_the_training_section_is_openwakeword_only():
    """A Colab notebook, a .onnx to drop in, and a phrase list this engine
    ships -- none of it applies to Vosk, which takes any phrase and needs no
    training, yet all of it was on screen while Vosk was selected."""
    start = LISTENING.index("a Colab notebook")
    # One condition on the box, rather than one per child. The box is what is
    # on screen, so hiding it hides the section -- and a child that forgets the
    # condition can no longer leak out of a hidden section.
    box = LISTENING.rindex("Card {", 0, start)
    head = LISTENING[box:LISTENING.index("\n\n", box)]
    assert "visible: page.s.owwLive" in head, head


# --- optional means not asked for ------------------------------------------

def test_the_install_does_not_prompt_for_openwakeword():
    """It asked during every fresh install, with gum's affirmative preselected.

    An optional component presented as a blocking question with Yes already
    chosen is a demand wearing a question mark. It belongs where someone goes
    looking for it, which is the settings page.
    """
    script = (ROOT / "install.sh").read_text()
    asks = [l.strip() for l in script.splitlines()
            if re.search(r"^\s*(if .*)?\bask \"", l)]

    # Not "only one prompt": the keybinds offer is a prompt, and a deliberate
    # one -- it writes to the user's own bindings.lua, so it must ask. The rule
    # is narrower than that. Nothing may ask about openWakeWord, because it is
    # optional and the settings page offers it.
    assert asks, "the uninstall confirm should still be here"
    for line in asks:
        assert "openWakeWord" not in line and "oww" not in line, line
    assert any("Remove the agentvoice" in l for l in asks)
    assert "Install openWakeWord as well?" not in script


def test_openwakeword_is_off_unless_asked_for_or_already_selected():
    """Three ways it should install: --oww, --yes --oww, or settings that
    already name it -- because then omitting it gives a daemon configured for
    an engine it cannot start. Not: a bare install, and not --yes alone."""
    script = (ROOT / "install.sh").read_text()
    assert "WANT_OWW=0" in script, "the default has to be off"
    forced = script[script.index("# Settings still override the default"):]
    forced = forced[:forced.index("Wake word: Vosk")]
    assert "engine // empty" in forced, "must read the configured engine"
    assert "WANT_OWW=1" in forced, "and install it when that engine is chosen"

    # --yes must no longer imply it: that only made sense while there was a
    # prompt for --yes to answer.
    assert "(( ASSUME_YES )); then\n  WANT_OWW=1" not in script


def test_the_install_says_where_to_get_it():
    script = (ROOT / "install.sh").read_text()
    assert "--oww" in script
    assert "Engine in the Agent Voice settings" in script


def test_the_endpoint_is_what_the_main_agent_runs_on():
    """It was a section of its own at the bottom of the page, "MODEL API
    ENDPOINT (OPTIONAL)", although what it does is replace the main agent:
    set both boxes and it answers instead of Omarchy's default. So it is now
    a choice on the main agent's card, and clearing it is choosing Omarchy's
    agent again.
    """
    agents = (ROOT / "pages" / "AgentSetupTab.qml").read_text()
    # Every agent is one Setup tab: the main agent's endpoint is its
    # Endpoint card, written through putMainEndpoint, which names each key.
    put_main = agents[agents.index("function putMainEndpoint("):]
    put_main = put_main[:put_main.index("\n  }")]
    for key in ("endpointUrl", "endpointModel", "endpointIsAgent"):
        assert f's.put("{key}", value)' in put_main, key
    assert "if (page.isMain) page.putMainEndpoint(key, value)" in agents
    runs_on = agents[agents.index('label: "Runs on"'):]
    runs_on = runs_on[:runs_on.index("\n        }")]
    assert 'page.write("agent", v)' in runs_on
    assert 'value: "omarchy"' in runs_on
    write = agents[agents.index("function write("):]
    assert 'case "agent": runOn(value); break' in write[:write.index("\n  }")]
    # The choice itself, shared by the picker and its reset.
    run_on = agents[agents.index("function runOn("):]
    run_on = run_on[:run_on.index("\n  }")]
    assert 's.put("endpointUrl", "")' in run_on, \
        "choosing Omarchy's agent must clear the endpoint, or it keeps answering"
