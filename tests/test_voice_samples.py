"""A voice can be heard before it is downloaded: samples/ holds a few seconds
of every voice the Voice page offers, and ▶ beside Download plays it.

What has to hold:

- **every offered voice has a recording and nothing else is in the folder**:
  a voice added to Settings.qml without one would show a ▶ that says "not
  downloaded", and a stray file is a megabyte nobody plays;
- **a recording is only ever the voice it is named after**: the rule the
  minute-long sample already kept (a preview of another voice is a preview
  that lies). A voice with no recording is refused, never given another's;
- **once a voice is on disk its recording is not played**: Test then reads
  the long sample in the real voice, at the agent's speed, which the
  recording cannot do;
- a recording that cannot be played says so and exits non-zero, because the
  page shows nothing for a button that silently did nothing;
- the files are what they claim: Ogg Opus, mono, about ten seconds, small.

Nothing here makes a sound: the player is handed in, or sounddevice is a fake.
"""
from __future__ import annotations

import array
import importlib.util
import re
import struct
import sys
import types
from pathlib import Path

import pytest

import paths
import supertonic
import voices
from conftest import ROOT
from qml_scan import scan

SAMPLES = ROOT / "samples"
OFFERED = re.findall(r'value: "((?:[a-z]{2}_[A-Z]{2}-)?[a-z][a-z0-9_]*-(?:x_low|low|medium|high))"',
                     (ROOT / "Settings.qml").read_text())
LIBRARY_ROW = ROOT / "ui" / "VoiceLibraryRow.qml"


@pytest.fixture
def lib(tmp_path, monkeypatch):
    """An empty voice library and an empty recordings folder; a player that
    records what it was asked to play; and a real one that must not run."""
    piper = tmp_path / "piper"
    piper.mkdir()
    clips = tmp_path / "samples"
    clips.mkdir()
    monkeypatch.setattr(paths, "models_dir", lambda: tmp_path)
    monkeypatch.setattr(voices, "piper_voices", lambda: piper)

    def never(path):
        raise AssertionError(f"the real player was reached for {path}")
    monkeypatch.setattr(voices, "play_clip", never)
    played: list[Path] = []
    return types.SimpleNamespace(root=tmp_path, piper=piper, clips=clips,
                                 played=played, play=played.append)


def _clip(folder: Path, voice: str, body: bytes = b"OggS" + b"\0" * 100) -> Path:
    path = folder / f"{voice}.ogg"
    path.write_bytes(body)
    return path


def _speaker(monkeypatch) -> list:
    """runtime.Speaker replaced by one that records what it was asked."""
    made: list = []

    class Speaker:
        def __init__(self, voice):
            made.append(["voice", voice])

        def say(self, text):
            made.append(["say", text])

    fake = types.ModuleType("runtime")
    fake.Speaker = Speaker
    fake.speed_pct = lambda n: n
    monkeypatch.setitem(sys.modules, "runtime", fake)
    return made


# --- the folder -------------------------------------------------------------------

def test_every_offered_voice_has_a_recording_and_nothing_else_is_there():
    assert len(OFFERED) >= 40 and len(set(OFFERED)) == len(OFFERED)
    here = sorted(p.name for p in SAMPLES.iterdir())
    assert here == sorted(f"{v}.ogg" for v in OFFERED)
    for v in OFFERED:
        assert voices.clip_for(v) == SAMPLES / f"{v}.ogg", v


def _pages(data: bytes):
    """(granule position, segments) of each Ogg page."""
    at = 0
    while at < len(data):
        assert data[at:at + 4] == b"OggS", f"no page at {at}"
        granule, = struct.unpack_from("<q", data, at + 6)
        count = data[at + 26]
        lacing = data[at + 27:at + 27 + count]
        body = at + 27 + count
        yield granule, data[body:body + sum(lacing)]
        at = body + sum(lacing)


@pytest.mark.parametrize("voice", OFFERED)
def test_a_recording_is_mono_opus_about_ten_seconds_and_small(voice):
    data = (SAMPLES / f"{voice}.ogg").read_bytes()
    pages = list(_pages(data))
    head = pages[0][1]
    assert head[:8] == b"OpusHead"
    channels, preskip = head[9], struct.unpack_from("<H", head, 10)[0]
    assert channels == 1
    seconds = (pages[-1][0] - preskip) / voices.CLIP_RATE
    # The same words in every voice; the slowest reader takes about 13s.
    assert 6 <= seconds <= 16, seconds
    assert 20_000 <= len(data) <= 150_000, len(data)
    assert len(data) <= voices.CLIP_MAX_BYTES


def test_the_lot_is_small_enough_to_ship_in_the_plugin():
    total = sum(p.stat().st_size for p in SAMPLES.iterdir())
    assert total < 4 * 1024 * 1024, total


def test_what_a_recording_says_is_a_few_seconds_of_plain_words():
    words = voices.PREVIEW.split()
    assert 25 <= len(words) <= 40, len(words)
    # Written as a reply reaches a voice: no digit for a model to misread.
    assert not re.search(r"\d", voices.PREVIEW)


# --- which file -------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["../samples/ryan-medium", "ryan", "", "a/b-low",
                                 "ryan-medium.ogg", "RYAN-medium", "ryan-medium\n"])
def test_only_a_voice_name_finds_a_recording(lib, bad):
    _clip(lib.clips, "ryan-medium")
    assert voices.clip_for(bad, lib.clips) is None


def test_an_empty_an_outsized_or_a_missing_file_is_no_recording(lib):
    assert voices.clip_for("ryan-medium", lib.clips) is None
    _clip(lib.clips, "ryan-medium", b"")
    assert voices.clip_for("ryan-medium", lib.clips) is None
    _clip(lib.clips, "ryan-medium", b"x" * (voices.CLIP_MAX_BYTES + 1))
    assert voices.clip_for("ryan-medium", lib.clips) is None
    (lib.clips / "amy-low.ogg").mkdir()
    assert voices.clip_for("amy-low", lib.clips) is None
    _clip(lib.clips, "ryan-medium", b"x" * voices.CLIP_MAX_BYTES)
    assert voices.clip_for("ryan-medium", lib.clips) == lib.clips / "ryan-medium.ogg"


# --- sample(): the recording, the voice, or neither ----------------------------

def test_a_voice_not_downloaded_plays_its_own_recording(lib, capsys, monkeypatch):
    made = _speaker(monkeypatch)
    mine = _clip(lib.clips, "ryan-medium")
    _clip(lib.clips, "ryan-high")
    _clip(lib.clips, "lessac-medium")
    assert voices.sample("ryan-medium", clips=lib.clips, play=lib.play) == 0
    assert lib.played == [mine]
    assert capsys.readouterr().out.split() == ["recording", "done"]
    assert made == []               # no voice was loaded to do it


def test_a_voice_with_no_recording_is_not_given_another(lib, capsys, monkeypatch):
    made = _speaker(monkeypatch)
    (lib.piper / "en_US-lessac-medium.onnx").write_bytes(b"x")
    _clip(lib.clips, "lessac-medium")
    _clip(lib.clips, "ryan-high")
    assert voices.sample("ryan-medium", clips=lib.clips, play=lib.play) == 1
    assert "error ryan-medium is not downloaded" in capsys.readouterr().out
    assert lib.played == [] and made == []


def test_a_voice_on_disk_is_read_in_the_voice_never_from_its_recording(lib, capsys, monkeypatch):
    made = _speaker(monkeypatch)
    (lib.piper / "en_GB-alan-medium.onnx").write_bytes(b"x")
    _clip(lib.clips, "en_GB-alan-medium")
    assert voices.sample("en_GB-alan-medium", 130, clips=lib.clips, play=lib.play) == 0
    assert lib.played == []
    assert made == [["voice", "en_GB-alan-medium"], ["say", voices.SAMPLE]]
    assert capsys.readouterr().out.split() == ["playing", "done"]


def test_a_supertonic_voice_is_heard_before_its_model_is_fetched(lib, capsys, monkeypatch):
    # Even with no sherpa-onnx: the recording needs nothing but itself.
    monkeypatch.setattr(supertonic, "runnable", lambda: False)
    mine = _clip(lib.clips, "supertonic_m3-high")
    assert voices.sample("supertonic_m3-high", clips=lib.clips, play=lib.play) == 0
    assert lib.played == [mine]
    assert capsys.readouterr().out.split() == ["recording", "done"]


def test_a_supertonic_model_on_disk_is_not_answered_with_a_recording(lib, capsys, monkeypatch):
    """With the model here the row says Test, and Test is the real voice: if
    it cannot run, that is what has to be said."""
    made = _speaker(monkeypatch)
    d = lib.root / paths.SUPERTONIC_MODEL
    d.mkdir()
    for name in paths.SUPERTONIC_FILES:
        (d / name).write_bytes(b"model")
    _clip(lib.clips, "supertonic_m3-high")
    monkeypatch.setattr(supertonic, "runnable", lambda: False)
    assert voices.sample("supertonic_m3-high", clips=lib.clips, play=lib.play) == 1
    assert "sherpa-onnx" in capsys.readouterr().out
    monkeypatch.setattr(supertonic, "runnable", lambda: True)
    assert voices.sample("supertonic_m3-high", clips=lib.clips, play=lib.play) == 0
    assert lib.played == [] and made[0] == ["voice", "supertonic_m3-high"]


def test_a_recording_that_cannot_be_played_says_so(lib, capsys):
    _clip(lib.clips, "ryan-medium")

    def broken(path):
        raise OSError("no output device")
    assert voices.sample("ryan-medium", clips=lib.clips, play=broken) == 1
    out = capsys.readouterr().out
    assert "error the recording of ryan-medium could not be played: no output device" in out
    assert "done" not in out


def test_a_bad_name_reaches_neither_the_voice_nor_a_recording(lib, capsys):
    _clip(lib.clips, "ryan-medium")
    assert voices.sample("../samples/ryan-medium", clips=lib.clips, play=lib.play) == 1
    assert "not the name of a Piper voice" in capsys.readouterr().out
    assert lib.played == []


def test_the_command_line_plays_from_the_folder_beside_the_daemon(monkeypatch, lib):
    """`agentvoice voice sample <voice>` is all the page sends: the folder is
    samples/ beside daemon/, which on an installed machine is the app copy
    (the test below is that install.sh puts them there)."""
    assert voices.CLIPS == ROOT / "samples"
    played = []
    monkeypatch.setattr(voices, "play_clip", played.append)
    assert voices.main(["sample", "supertonic_f2-high", "120"]) == 0
    assert played == [ROOT / "samples" / "supertonic_f2-high.ogg"]


# --- the installed copy ----------------------------------------------------------

def _plugin(tmp_path: Path, with_samples: bool) -> Path:
    import shutil
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    for d in ("daemon", "bin", "desktop") + (("samples",) if with_samples else ()):
        shutil.copytree(ROOT / d, plugin / d, ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("install.sh", "requirements.txt", "requirements-openwakeword.txt",
              "requirements-sherpa.txt", "models.lock", "manifest.json", "ui/TourSteps.js", "ui/SettingsIndex.js"):
        (plugin / f).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / f, plugin / f)
    return plugin


def test_an_install_carries_the_recordings_to_where_the_command_looks(tmp_path):
    """The installed `agentvoice` runs from the app copy, not the plugin
    folder, so recordings left behind in the plugin folder are recordings
    nothing plays: every ▶ would answer "not downloaded". Run for real: the
    installer's own copy step, then the installed voices.py asked for one."""
    import subprocess
    from test_uninstall import _install_tree, _run_section
    app = _install_tree(tmp_path)
    assert not (app / "samples").exists()
    done = _run_section(_plugin(tmp_path, with_samples=True), app)
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in (app / "samples").iterdir()) == sorted(f"{v}.ogg" for v in OFFERED)
    asked = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys; sys.path.insert(0, sys.argv[1]); import voices; "
         "print(voices.clip_for('supertonic_m1-high'))", str(app / "daemon")],
        capture_output=True, text=True, timeout=60)
    assert asked.stdout.strip() == str(app / "samples" / "supertonic_m1-high.ogg"), asked.stderr


def test_a_tree_without_recordings_still_installs(tmp_path):
    from test_uninstall import _install_tree, _run_section
    app = _install_tree(tmp_path)
    (app / "samples").mkdir()
    (app / "samples" / "old.ogg").write_bytes(b"from the previous build")
    done = _run_section(_plugin(tmp_path, with_samples=False), app)
    assert done.returncode == 0, done.stderr
    assert (app / "daemon").is_dir() and not (app / "samples").exists()


def test_a_deploy_refuses_a_stray_recording_as_it_does_a_stray_module():
    """What install.sh copies whole is what agentvoice-deploy must find
    clean, or a file no checked commit has is installed."""
    deploy = (ROOT / "bin" / "agentvoice-deploy").read_text()
    assert 'ls-files --others -- daemon bin desktop samples)' in deploy
    install = (ROOT / "install.sh").read_text()
    assert 'if [[ -d "$ROOT/samples" ]]; then cp -r "$ROOT/samples" "$APP/"; fi' in install


# --- playing ----------------------------------------------------------------------

def test_playing_writes_the_whole_recording_in_interruptible_slices(monkeypatch):
    opened, wrote = [], []

    class Stream:
        def __init__(self, **kw): opened.append(kw)
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def write(self, data): wrote.append(bytes(data))

    fake = types.ModuleType("sounddevice")
    fake.RawOutputStream = Stream
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    pcm = bytes(range(256)) * 1000          # 256000 bytes: 2.67s
    monkeypatch.setattr(voices, "decode_clip", lambda path: pcm)
    voices.play_clip(Path("x.ogg"))
    assert opened == [{"samplerate": 48000, "channels": 1, "dtype": "int16"}]
    assert b"".join(wrote) == pcm
    # A twentieth of a second each, in whole samples.
    assert max(len(w) for w in wrote) == 4800 and all(len(w) % 2 == 0 for w in wrote)


@pytest.mark.parametrize("voice", ["lessac-medium", "kathleen-low", "en_GB-cori-high",
                                   "supertonic_m1-high", "supertonic_f5-high"])
def test_a_recording_decodes_to_speech(voice):
    pytest.importorskip("av")              # what the daemon reads them with
    pcm = voices.decode_clip(SAMPLES / f"{voice}.ogg")
    samples = array.array("h", pcm)
    seconds = len(samples) / voices.CLIP_RATE
    assert 6 <= seconds <= 16, seconds
    # Speech, not silence and not a wall of noise: loud somewhere, and quiet
    # for a good part of it (the pauses between the three sentences).
    assert max(abs(s) for s in samples[::7]) > 8000
    quiet = sum(1 for s in samples[::7] if abs(s) < 300)
    assert quiet > len(samples[::7]) * 0.08


def _renderer():
    spec = importlib.util.spec_from_file_location("render_samples",
                                                  ROOT / "bench" / "render-samples.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_recorder_records_exactly_what_the_page_offers():
    assert _renderer().offered() == OFFERED


def test_what_the_recorder_writes_is_what_the_daemon_reads(tmp_path):
    pytest.importorskip("av")
    np = pytest.importorskip("numpy")
    rate = 22050
    t = np.arange(rate * 2) / rate
    tone = (np.sin(2 * np.pi * 440 * t) * 12000).astype(np.int16)
    dest = tmp_path / "tone.ogg"
    _renderer().encode(tone.tobytes(), rate, dest)
    assert [p.name for p in tmp_path.iterdir()] == ["tone.ogg"]     # no temp file left
    back = np.frombuffer(voices.decode_clip(dest), dtype=np.int16)
    assert abs(len(back) / voices.CLIP_RATE - 2.0) < 0.05
    # Still the tone: 440Hz crosses zero 880 times a second.
    crossings = int(np.sum(np.signbit(back[:-1]) != np.signbit(back[1:]))) / 2.0
    assert 850 <= crossings <= 910, crossings


# --- the row ----------------------------------------------------------------------

def _hear() -> str:
    sc = scan(LIBRARY_ROW)
    start = sc.nocomment.index("id: hearButton")
    open_ = sc.nocomment.rindex("ActionButton {", 0, start)
    return sc.nocomment[open_:sc.closes[sc.nocomment.index("{", open_)]]


def test_a_voice_not_on_disk_has_a_button_that_plays_it():
    hear = _hear()
    # The same signal Test raises, so the page wires one thing.
    assert "onClicked: row.test()" in hear
    assert "visible: !row.onDisk && !row.downloading && !row.queued" in hear
    assert "selected: row.playing" in hear
    # An icon alone says nothing to a screen reader or on hover.
    assert "accessibleName:" in hear and '"Hear a recording of " + row.label' in hear
    assert "Nothing is downloaded." in hear


def test_the_page_sends_one_command_for_either_kind_of_test():
    """The overlay does not decide between the recording and the voice: the
    daemon does, from what is on disk at that moment."""
    text = scan(ROOT / "Settings.qml").nocomment
    assert text.count('["agentvoice", "voice", "sample", v, String(pace)]') == 1
    page = scan(ROOT / "pages" / "VoicePage.qml").nocomment
    assert "onTest: page.s.playSample(modelData.value)" in page
    assert "plays a few seconds of a voice before you fetch it" in page


def test_a_sample_that_did_not_play_is_said_on_the_page():
    """A control that does nothing must say why (CLAUDE.md): the command's
    `error` line reaches the page, and the next try clears it."""
    text = scan(ROOT / "Settings.qml").nocomment
    start = text.index("id: sampler")
    sampler = text[start:text.index("function removeVoice", start)]
    assert 'if (l.indexOf("error ") === 0) root.sampleError = ' in sampler
    play = text[text.index("function playSample"):text.index("function stopSample")]
    assert 'root.sampleError = ""' in play
    page = scan(ROOT / "pages" / "VoicePage.qml").nocomment
    assert 'visible: page.s.sampleError !== ""' in page
    assert '"Could not play — " + page.s.sampleError' in page
