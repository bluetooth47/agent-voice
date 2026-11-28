"""Supertonic, the second speech engine: ten voices inside one model.

What has to hold: a Supertonic voice is a valid voice everywhere a Piper one
is; it falls back to a Piper voice, out loud, when its model or sherpa-onnx
is missing; its archive arrives verified and only the engine's files come out
of it; and the numbers it would misread are written as words before it sees
them. Nothing here loads the model: the engine is a fake, so this runs on a
runner with no sherpa-onnx and no numpy.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from pathlib import Path

import pytest

import paths
import supertonic
import voices

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = f"{paths.SUPERTONIC_MODEL}.tar.bz2"


@pytest.fixture
def models(tmp_path, monkeypatch):
    """An empty models folder, with a Piper folder holding the default."""
    import runtime
    monkeypatch.setattr(paths, "models_dir", lambda: tmp_path)
    piper = tmp_path / "piper"
    piper.mkdir()
    (piper / "en_US-lessac-medium.onnx").write_bytes(b"x")
    monkeypatch.setattr(runtime, "piper_voices", lambda: piper)
    return tmp_path


def _install(models: Path, skip: str = "") -> Path:
    d = models / paths.SUPERTONIC_MODEL
    d.mkdir(parents=True, exist_ok=True)
    for name in paths.SUPERTONIC_FILES:
        if name != skip:
            (d / name).write_bytes(b"model")
    return d


def _archive(files: dict[str, bytes], extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as tar:
        for name, body in files.items():
            info = tarfile.TarInfo(f"{paths.SUPERTONIC_MODEL}/{name}")
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
        for info in extra or ():
            tar.addfile(info)
    return buf.getvalue()


def _lock(tmp_path: Path, body: bytes | None) -> Path:
    p = tmp_path / "models.lock"
    line = f"sha256 {ARCHIVE} {hashlib.sha256(body).hexdigest()}\n" if body is not None else ""
    p.write_text(f"revision piper {'c' * 40}\n{line}")
    return p


class Served:
    def __init__(self, body: bytes):
        self.body, self.asked = body, []

    def open(self, url, timeout=None):
        self.asked.append(url)
        resp = io.BytesIO(self.body)
        resp.headers = {"Content-Length": str(len(self.body))}
        return _Ctx(resp)


class _Ctx:
    def __init__(self, r): self.r = r
    def __enter__(self): return self.r
    def __exit__(self, *a): return False


# --- the names -------------------------------------------------------------------

def test_ten_voices_five_of_each_numbered_as_the_voice_file_orders_them():
    v = paths.SUPERTONIC_VOICES
    assert len(v) == 10 and sorted(v.values()) == list(range(10))
    # voice.bin is built from F1..F5 then M1..M5.
    assert v["supertonic_f1-high"] == 0 and v["supertonic_f5-high"] == 4
    assert v["supertonic_m1-high"] == 5 and v["supertonic_m5-high"] == 9


def test_every_name_has_the_shape_every_checker_already_accepts():
    """The settings, the launcher and the installer each check a voice name's
    shape on their own; a Supertonic name passes all three as it is."""
    bash = re.compile(r"^([a-z]{2}_[A-Z]{2}-)?[a-z][a-z0-9_]*-(x_low|low|medium|high)$")
    install = (ROOT / "install.sh").read_text()
    qml = (ROOT / "Settings.qml").read_text()
    assert bash.pattern in install and bash.pattern in qml
    for name in paths.SUPERTONIC_VOICES:
        assert paths.VOICE_ID.fullmatch(name), name
        assert bash.match(name), name
        assert voices.check_name(name) == name


def test_a_supertonic_voice_is_a_valid_agent_voice(cfg_factory):
    cfg = cfg_factory(voiceAgents=[{"name": "juno", "voice": "supertonic_m3-high"}])
    assert cfg.agents()[0]["voice"] == "supertonic_m3-high"


def test_the_screen_the_manifest_and_the_daemon_offer_the_same_ten():
    qml = set(re.findall(r'value: "(supertonic_[a-z0-9]+-high)"',
                         (ROOT / "Settings.qml").read_text()))
    manifest = json.loads((ROOT / "manifest.json").read_text())
    options = next(f["options"] for f in manifest["barWidget"]["schema"]
                   if f.get("key") == "voice")
    assert qml == set(paths.SUPERTONIC_VOICES)
    assert {o for o in options if o.startswith("supertonic_")} == set(paths.SUPERTONIC_VOICES)


def test_the_settings_scan_names_the_same_model_and_files_as_the_daemon():
    """The screen decides "downloaded" with a shell loop of its own; a file
    the daemon needs and the loop does not check is a voice shown as present
    that then falls back."""
    qml = (ROOT / "Settings.qml").read_text()
    assert paths.SUPERTONIC_MODEL in qml
    for name in paths.SUPERTONIC_FILES:
        assert name in qml, name


def test_the_archive_is_pinned_and_named_the_same_everywhere():
    _, hashes = voices.lock()
    assert ARCHIVE in hashes
    assert voices.SUPERTONIC_URL.startswith("https://") and voices.SUPERTONIC_URL.endswith(ARCHIVE)
    for script in ("install.sh", "bench/pin-models.sh"):
        assert ARCHIVE.removesuffix(".tar.bz2") in (ROOT / script).read_text(), script
    install = (ROOT / "install.sh").read_text()
    for name in paths.SUPERTONIC_FILES:
        assert f'"$SUPERTONIC_MODEL/{name}"' in install, name


# --- on disk, and falling back ---------------------------------------------------

def test_present_means_every_file(models):
    assert paths.supertonic_model() is None
    _install(models, skip="vocoder.int8.onnx")
    assert paths.supertonic_model() is None and not paths.voice_on_disk("supertonic_m1-high")
    _install(models)
    assert paths.supertonic_model() == models / paths.SUPERTONIC_MODEL
    assert paths.voice_on_disk("supertonic_m1-high")


def test_with_the_model_and_the_package_the_voice_is_used(models, monkeypatch):
    from runtime import Speaker
    _install(models)
    monkeypatch.setattr(supertonic, "runnable", lambda: True)
    assert Speaker._resolve("supertonic_m2-high") == ("supertonic_m2-high", "")


def test_without_the_model_another_voice_speaks_and_says_so(models, monkeypatch):
    from runtime import Speaker
    monkeypatch.setattr(supertonic, "runnable", lambda: True)
    assert Speaker._resolve("supertonic_m2-high") == ("lessac-medium", "supertonic_m2-high")


def test_without_sherpa_onnx_another_voice_speaks_rather_than_none(models, monkeypatch):
    """The model on disk and no package to run it: constructing the voice
    would raise on every poll, which is the silent daemon _resolve exists to
    prevent."""
    from runtime import Speaker
    _install(models)
    monkeypatch.setattr(supertonic, "runnable", lambda: False)
    assert Speaker._resolve("supertonic_m2-high") == ("lessac-medium", "supertonic_m2-high")


def test_a_substitution_ends_when_the_model_arrives(models, monkeypatch):
    from runtime import Speaker
    monkeypatch.setattr(supertonic, "runnable", lambda: True)
    sp = Speaker.__new__(Speaker)
    sp.substituted_for = "supertonic_m2-high"
    assert not sp.superseded()
    _install(models)
    assert sp.superseded()


def test_a_supertonic_voice_is_never_the_substitute(models, monkeypatch):
    """What stands in for a missing voice is a Piper one: the default, which
    every install has."""
    from runtime import Speaker
    _install(models)
    monkeypatch.setattr(supertonic, "runnable", lambda: True)
    assert Speaker._resolve("joe-medium") == ("lessac-medium", "joe-medium")


# --- the voice object ------------------------------------------------------------

class FakeEngine:
    sample_rate = 44100

    def __init__(self):
        self.calls = []

    def generate(self, text, sid, speed):
        self.calls.append((text, sid, speed))
        return ([0.0] * 4 if text.strip(" .") else []), 44100


@pytest.fixture
def fake(models, monkeypatch):
    _install(models)
    eng = FakeEngine()
    monkeypatch.setattr(supertonic, "to_int16", lambda samples: b"\0\0" * len(samples))
    return eng


def test_a_voice_is_a_speaker_number_over_the_shared_model(fake):
    v = supertonic.SupertonicVoice("supertonic_m4-high", load=lambda folder: fake)
    assert v.sid == 8 and v.config.sample_rate == 44100
    chunks = list(v.synthesize("Hello there.", speed=1.25))
    assert [c.audio_int16_bytes for c in chunks] == [b"\0\0" * 4]
    assert fake.calls == [("Hello there.", 8, 1.25)]


def test_text_that_makes_no_sound_yields_nothing(fake):
    v = supertonic.SupertonicVoice("supertonic_f1-high", load=lambda folder: fake)
    assert list(v.synthesize(".")) == []


def test_the_model_reads_words_not_digits(fake):
    v = supertonic.SupertonicVoice("supertonic_m1-high", load=lambda folder: fake)
    list(v.synthesize("Open runtime.py at line 1716."))
    assert fake.calls[0][0] == "Open runtime dot py at line one thousand seven hundred sixteen."


def test_something_that_is_not_a_supertonic_voice_is_refused(fake):
    with pytest.raises(ValueError):
        supertonic.SupertonicVoice("ryan-high", load=lambda folder: fake)


def test_a_missing_model_is_said_plainly(models):
    with pytest.raises(FileNotFoundError):
        supertonic.SupertonicVoice("supertonic_m1-high", load=lambda folder: None)


def _speaker(fake, monkeypatch, voice="supertonic_m1-high"):
    import runtime
    monkeypatch.setattr(supertonic, "runnable", lambda: True)
    monkeypatch.setattr(supertonic, "engine", lambda folder: fake)
    real = supertonic.SupertonicVoice
    monkeypatch.setattr(supertonic, "SupertonicVoice",
                        lambda v: real(v, load=lambda folder: fake))
    return runtime.Speaker(voice)


def test_the_speaker_loads_it_without_piper(fake, monkeypatch):
    """No `import piper` on the way to a Supertonic voice: the stream opens
    at the model's own rate, and the name is the one asked for."""
    import sys
    monkeypatch.setitem(sys.modules, "piper", None)     # importing it raises
    sp = _speaker(fake, monkeypatch)
    assert sp.name == sp.requested == "supertonic_m1-high"
    assert sp.substituted_for == "" and sp._rate == 44100


def test_speed_is_asked_for_directly_and_changes_what_is_rendered(fake, monkeypatch):
    """Always in the options, so a sentence rendered ahead at one speed is
    not the one played after the speed changes."""
    sp = _speaker(fake, monkeypatch)
    assert sp._opts() == {"speed": 1.0}
    sp.speed = 150
    assert sp._opts() == {"speed": 1.5}
    sp.speed = 9000                     # clamped, like any other speed
    assert sp._opts() == {"speed": 2.0}


def test_a_piper_speaker_is_left_exactly_as_it_was():
    from runtime import Speaker
    sp = Speaker.__new__(Speaker)
    assert sp._supertonic is False and sp._opts() == {}


def test_the_render_worker_drives_it_like_a_piper_voice(fake, monkeypatch):
    np = pytest.importorskip("numpy")
    monkeypatch.undo()                  # the real to_int16, now numpy is here
    import runtime
    eng = FakeEngine()
    sp = runtime.Speaker.__new__(runtime.Speaker)
    sp._supertonic = True
    sp._voice = types_voice(eng)
    sp.speed = 125
    sp._ahead()
    job = runtime._Render("Version 2.1 is out.", sp._opts())
    sp._render(job)
    assert job.done and job.error is None
    assert eng.calls == [("Version two point one is out.", 5, 1.25)]
    assert len(job.chunks) == 1 and job.chunks[0].dtype == np.int16


def types_voice(eng):
    v = supertonic.SupertonicVoice.__new__(supertonic.SupertonicVoice)
    v.sid, v._engine, v.config = 5, eng, supertonic._Config(44100)
    return v


def test_samples_are_clipped_not_wrapped():
    np = pytest.importorskip("numpy")
    pcm = np.frombuffer(supertonic.to_int16([0.0, 1.0, -1.0, 1.7, -3.0]), dtype=np.int16)
    assert pcm.tolist() == [0, 32767, -32767, 32767, -32767]


def test_one_model_serves_every_voice_and_goes_when_the_last_one_does(monkeypatch):
    built = []

    class Model:
        def __init__(self, folder):
            built.append(folder)

    monkeypatch.setattr(supertonic, "_Engine", Model)
    a = supertonic.engine(Path("/m"))
    assert supertonic.engine(Path("/m")) is a and built == [Path("/m")]
    del a
    import gc
    gc.collect()
    supertonic.engine(Path("/m"))
    assert len(built) == 2


def test_a_broken_or_old_sherpa_onnx_reads_as_absent(monkeypatch):
    import sys
    import types
    monkeypatch.setattr(supertonic, "_RUNNABLE", None)
    monkeypatch.setattr(supertonic.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setitem(sys.modules, "sherpa_onnx", types.ModuleType("sherpa_onnx"))
    assert supertonic.runnable() is False       # imports, knows no Supertonic
    monkeypatch.setattr(supertonic, "_RUNNABLE", None)
    monkeypatch.setattr(supertonic.importlib.util, "find_spec", lambda name: None)
    assert supertonic.runnable() is False


# --- numbers as words ------------------------------------------------------------

@pytest.mark.parametrize("n, words", [
    ("0", "zero"), ("7", "seven"), ("13", "thirteen"), ("20", "twenty"), ("46", "forty six"),
    ("100", "one hundred"), ("112", "one hundred twelve"), ("1716", "one thousand seven hundred sixteen"),
    ("4920", "four thousand nine hundred twenty"), ("44100", "forty four thousand one hundred"),
    ("1000000", "one million"), ("2000005", "two million five"),
    ("007", "zero zero seven"), ("1234567890123456", "one two three four five six seven eight nine "
                                                     "zero one two three four five six"),
])
def test_a_whole_number(n, words):
    assert supertonic.number_words(n) == words


@pytest.mark.parametrize("text, said", [
    # The five sentences it was measured getting wrong (FINDINGS §59).
    ("Open runtime.py at line 1716.",
     "Open runtime dot py at line one thousand seven hundred sixteen."),
    ("It cost $3.50, which is 15% less than before.",
     "It cost three dollars and fifty cents, which is fifteen percent less than before."),
    ("All 4,920 tests passed in 5 minutes and 46 seconds.",
     "All four thousand nine hundred twenty tests passed in five minutes and forty six seconds."),
    ("The file is 128.7 megabytes, and version 2.0.1 is installed.",
     "The file is one hundred twenty eight point seven megabytes, and version two point zero "
     "point one is installed."),
    ("Commit 9e2f94c is on the dev branch.", "Commit nine e two f nine four c is on the dev branch."),
    # Money.
    ("$1, $1,200.01 and $5.", "one dollar, one thousand two hundred dollars and one cent and five dollars."),
    # A sentence that ends in a number keeps its full stop.
    ("Version 2.1. Next.", "Version two point one. Next."),
    ("It is on line 12.", "It is on line twelve."),
    # Units, clocks, ordinals.
    ("It took 0.97s at 1.5x.", "It took zero point nine seven s at one point five x."),
    ("At 13:05 and 5:00.", "At thirteen oh five and five o'clock."),
    ("The 1st, 2nd, 3rd, 12th, 20th and 101st.",
     "The first, second, third, twelfth, twentieth and one hundred first."),
    # Names with a number in them carry one number; a code is spelled.
    ("M31 and sha256 on an i7.", "M thirty one and sha two hundred fifty six on an i seven."),
    # Paths and names.
    ("See bin/agentvoice-check and voice_stem.", "See bin slash agentvoice-check and voice stem."),
    ("In ~/Projects.", "In home slash Projects."),
    ("3 + 4 = 7, e.g. this & that.", "three plus four equals seven, for example this and that."),
    # Nothing to do.
    ("Still just Ryan.", "Still just Ryan."),
    ("", ""),
])
def test_what_is_said(text, said):
    assert supertonic.spoken(text) == said


def test_no_digit_reaches_the_model():
    text = ("On 2026-11-28 at 10:30:15, 1,234.56 of 10.0.0.1 cost $0.99; x86_64, A1B2, "
            "-3, 5-10, .5, 3/4, 100%, 2x, 44.1kHz.")
    assert not re.search(r"\d", supertonic.spoken(text))


# --- fetching and removing -------------------------------------------------------

@pytest.fixture
def runs(monkeypatch):
    monkeypatch.setattr(supertonic, "runnable", lambda: True)


def _files() -> dict[str, bytes]:
    return {name: f"<{name}>".encode() for name in paths.SUPERTONIC_FILES}


def test_the_archive_arrives_verified_and_only_its_model_is_kept(tmp_path, capsys, runs):
    body = _archive({**_files(), "README.md": b"not needed", "LICENSE": b"MIT"})
    served = Served(body)
    assert voices.fetch("supertonic_m1-high", folder=tmp_path,
                        lock_path=_lock(tmp_path, body), opener=served) == 0
    dest = tmp_path / paths.SUPERTONIC_MODEL
    assert sorted(p.name for p in dest.iterdir()) == sorted(paths.SUPERTONIC_FILES)
    assert (dest / "voice.bin").read_bytes() == b"<voice.bin>"
    assert served.asked == [voices.SUPERTONIC_URL]
    out = capsys.readouterr().out
    assert out.rstrip().endswith("progress 100\ndone")
    # Neither the archive nor a temporary folder is left beside it.
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        ["models.lock", paths.SUPERTONIC_MODEL])


def test_any_of_the_ten_fetches_the_same_model_once(tmp_path, runs):
    body = _archive(_files())
    served = Served(body)
    lock = _lock(tmp_path, body)
    assert voices.fetch("supertonic_f3-high", folder=tmp_path, lock_path=lock, opener=served) == 0
    assert voices.fetch("supertonic_m5-high", folder=tmp_path, lock_path=lock, opener=served) == 0
    assert len(served.asked) == 1


def test_a_substituted_archive_leaves_nothing(tmp_path, capsys, runs):
    good = _archive(_files())
    assert voices.fetch("supertonic_m1-high", folder=tmp_path, lock_path=_lock(tmp_path, good),
                        opener=Served(good + b"tampered")) == 1
    assert "does not match the hash" in capsys.readouterr().out
    assert [p.name for p in tmp_path.iterdir()] == ["models.lock"]


def test_an_archive_with_no_recorded_hash_is_not_fetched(tmp_path, capsys, runs):
    served = Served(_archive(_files()))
    assert voices.fetch("supertonic_m1-high", folder=tmp_path, lock_path=_lock(tmp_path, None),
                        opener=served) == 1
    assert "not in models.lock" in capsys.readouterr().out and served.asked == []


def test_an_archive_missing_a_file_installs_nothing(tmp_path, capsys, runs):
    files = _files()
    del files["vocoder.int8.onnx"]
    body = _archive(files)
    assert voices.fetch("supertonic_m1-high", folder=tmp_path, lock_path=_lock(tmp_path, body),
                        opener=Served(body)) == 1
    assert "vocoder.int8.onnx" in capsys.readouterr().out
    assert [p.name for p in tmp_path.iterdir()] == ["models.lock"]


def test_a_link_inside_the_archive_is_not_followed(tmp_path, capsys, runs):
    """Even with the right hash: a member that is not a plain file is
    refused, and nothing is written outside the model folder."""
    files = _files()
    del files["voice.bin"]
    link = tarfile.TarInfo(f"{paths.SUPERTONIC_MODEL}/voice.bin")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    escape = tarfile.TarInfo("../outside.txt")
    escape.size = 0
    body = _archive(files, extra=[link, escape])
    inner = tmp_path / "models"
    inner.mkdir()
    assert voices.fetch("supertonic_m1-high", folder=inner, lock_path=_lock(tmp_path, body),
                        opener=Served(body)) == 1
    assert "not a plain file" in capsys.readouterr().out
    assert list(inner.iterdir()) == [] and not (tmp_path / "outside.txt").exists()


def test_it_is_not_downloaded_where_nothing_could_play_it(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(supertonic, "runnable", lambda: False)
    served = Served(b"")
    assert voices.fetch("supertonic_m1-high", folder=tmp_path, lock_path=_lock(tmp_path, b""),
                        opener=served) == 1
    assert "sherpa-onnx" in capsys.readouterr().out and served.asked == []


def test_removing_one_removes_the_model_and_leaves_piper_alone(tmp_path, capsys):
    _install(tmp_path)
    (tmp_path / "en_US-ryan-high.onnx").write_bytes(b"x")
    assert voices.remove("supertonic_f2-high", folder=tmp_path) == 0
    assert [p.name for p in tmp_path.iterdir()] == ["en_US-ryan-high.onnx"]
    assert "done" in capsys.readouterr().out


def test_a_sample_never_plays_a_substitute(models, capsys, monkeypatch):
    monkeypatch.setattr(supertonic, "runnable", lambda: True)
    none = models / "no-recordings"
    assert voices.sample("supertonic_m1-high", clips=none) == 1
    assert "not downloaded" in capsys.readouterr().out
    _install(models)
    monkeypatch.setattr(supertonic, "runnable", lambda: False)
    assert voices.sample("supertonic_m1-high", clips=none) == 1
    assert "sherpa-onnx" in capsys.readouterr().out
