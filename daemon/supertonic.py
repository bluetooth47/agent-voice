"""Supertonic 3, the second speech engine, run through sherpa-onnx.

Piper is one model file per voice. Supertonic is one model holding ten
voices -- five female, five male -- chosen by a speaker number, so every
agent speaking in a Supertonic voice shares a single loaded model here.

Why it exists: Piper's catalogue has one male voice at high quality, and two
agents wearing it cannot be told apart by ear. Of the four other engines the
installed sherpa-onnx can run, this was the only one that both kept pace with
Piper on this machine and said every word it was given (FINDINGS §59): it
reads characters, not a pronunciation list, so a name it has never seen is
spoken rather than skipped.

`SupertonicVoice` looks enough like `piper.PiperVoice` for `runtime.Speaker`
to drive either: `synthesize()` yields chunks carrying `audio_int16_bytes`,
and `config` carries the sample rate. Everything heavy is imported inside the
functions that use it, like the rest of the daemon.
"""
from __future__ import annotations

import importlib.util
import re
import threading
import weakref
from pathlib import Path

from paths import SUPERTONIC_VOICES, supertonic_model

#: What the model produces. Twice Piper's 22050Hz, which is most of why it
#: sounds fuller; the output stream is opened at whatever the voice says.
SAMPLE_RATE = 44100

#: Denoising steps per sentence: the model's own default. Time is linear in
#: it -- 2 steps is twice as fast and audibly rougher (FINDINGS §59).
STEPS = 5

#: Threads for the model. Two measured fastest here: four were a quarter
#: slower on every sentence (this is a four-core machine, and the other four
#: are hyperthreads), and one was 45 to 70% slower (FINDINGS §59).
THREADS = 2

#: The model speaks 31 languages and has to be told which; the voices here
#: are offered as English ones.
LANG = "en"

_RUNNABLE: bool | None = None
_LOCK = threading.Lock()
#: One loaded model per directory, shared by every voice and held only for as
#: long as some voice holds it -- so replacing the last Supertonic speaker
#: frees it, which is what Pipeline._release() expects of a dropped model.
_ENGINES: "weakref.WeakValueDictionary[str, _Engine]" = weakref.WeakValueDictionary()


def runnable() -> bool:
    """sherpa-onnx is installed and new enough to know Supertonic.

    The package is optional (install.sh --sherpa), and Supertonic arrived in
    its 2.x line, so an older wheel imports fine and has no such model.
    """
    global _RUNNABLE
    if _RUNNABLE is None:
        try:
            if importlib.util.find_spec("sherpa_onnx") is None:
                _RUNNABLE = False
            else:
                import sherpa_onnx
                _RUNNABLE = all(hasattr(sherpa_onnx, n) for n in (
                    "OfflineTtsSupertonicModelConfig", "GenerationConfig"))
        except Exception:               # a broken wheel is an absent one
            _RUNNABLE = False
    return _RUNNABLE


def usable() -> bool:
    """A Supertonic voice can speak: the package runs it and the model is
    all on disk."""
    return supertonic_model() is not None and runnable()


class _Engine:
    """The loaded model. Its own class so it can be weakly referenced."""

    def __init__(self, folder: Path) -> None:
        import sherpa_onnx as so
        d = Path(folder)
        config = so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
            supertonic=so.OfflineTtsSupertonicModelConfig(
                duration_predictor=str(d / "duration_predictor.int8.onnx"),
                text_encoder=str(d / "text_encoder.int8.onnx"),
                vector_estimator=str(d / "vector_estimator.int8.onnx"),
                vocoder=str(d / "vocoder.int8.onnx"),
                tts_json=str(d / "tts.json"),
                unicode_indexer=str(d / "unicode_indexer.bin"),
                voice_style=str(d / "voice.bin")),
            num_threads=THREADS, provider="cpu"))
        if not config.validate():
            raise RuntimeError(f"sherpa-onnx refused the Supertonic model at {d}")
        self._so = so
        self.tts = so.OfflineTts(config)
        self.sample_rate = int(getattr(self.tts, "sample_rate", 0) or SAMPLE_RATE)

    def generate(self, text: str, sid: int, speed: float):
        """(samples, sample_rate) for `text`: floats in -1..1."""
        g = self._so.GenerationConfig()
        g.sid = sid
        g.speed = speed
        g.num_steps = STEPS
        g.extra = {"lang": LANG}
        audio = self.tts.generate(text, g)
        return audio.samples, audio.sample_rate


def engine(folder: Path) -> _Engine:
    """The model at `folder`, loaded once and shared."""
    key = str(folder)
    with _LOCK:
        found = _ENGINES.get(key)
        if found is None:
            found = _ENGINES[key] = _Engine(folder)
        return found


class _Config:
    """The two things Speaker reads off a voice's config."""

    #: Supertonic has no pace of its own to correct for: speed is asked for
    #: directly, so this stays 1 and Speaker's Piper arithmetic is unused.
    length_scale = 1.0

    def __init__(self, sample_rate: int) -> None:
        self.sample_rate = sample_rate


class _Chunk:
    __slots__ = ("audio_int16_bytes", "sample_rate")

    def __init__(self, pcm: bytes, sample_rate: int) -> None:
        self.audio_int16_bytes = pcm
        self.sample_rate = sample_rate


def to_int16(samples) -> bytes:
    """Float samples in -1..1 as 16-bit PCM, clipped rather than wrapped: a
    sample a hair over 1.0 would otherwise come out as a full-scale click."""
    import numpy as np
    a = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    return (a * 32767.0).astype(np.int16).tobytes()


# --- saying numbers ---------------------------------------------------------
#
# Piper's phonemizer turns "1716" and "$3.50" into words before the model
# sees them. Supertonic reads characters, and digits and symbols are where it
# goes wrong: measured by transcribing its own output, "line 1716" came back
# as "line 716", "$3.50" as "$3", "runtime.py" as "runtime PI" and "4,920"
# as noise, while the same sentences with the numbers written as words came
# back exact from every voice (FINDINGS §59). So the words are written here.

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve "
         "thirteen fourteen fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_SCALES = ("", " thousand", " million", " billion", " trillion")
_ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth",
             "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


def _digits(run: str) -> str:
    """Each digit by name: how a code, a version part or a hash is read."""
    return " ".join(_ONES[int(c)] for c in run)


def _under_thousand(n: int) -> str:
    parts = []
    if n >= 100:
        parts.append(_ONES[n // 100] + " hundred")
        n %= 100
    if n >= 20:
        parts.append(_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))
    elif n or not parts:
        parts.append(_ONES[n])
    return " ".join(parts)


def number_words(run: str) -> str:
    """A run of digits as a spoken whole number.

    Digit by digit when it starts with a zero ("007", a code rather than a
    quantity) or is longer than the scales here name.
    """
    if (len(run) > 1 and run[0] == "0") or len(run) > 15:
        return _digits(run)
    n = int(run)
    if n < 1000:
        return _under_thousand(n)
    groups = []
    scale = 0
    while n:
        n, part = divmod(n, 1000)
        if part:
            groups.append(_under_thousand(part) + _SCALES[scale])
        scale += 1
    return " ".join(reversed(groups))


def _ordinal(run: str) -> str:
    words = number_words(run).split(" ")
    last = words[-1]
    if last in _ORDINALS:
        words[-1] = _ORDINALS[last]
    elif last.endswith("y"):
        words[-1] = last[:-1] + "ieth"
    else:
        words[-1] = last + "th"
    return " ".join(words)


def _whole(text: str) -> str:
    return number_words(text.replace(",", ""))


def _money(m: re.Match) -> str:
    dollars, cents = int(m.group(1).replace(",", "")), m.group(2)
    out = f"{_whole(m.group(1))} dollar{'' if dollars == 1 else 's'}"
    if cents and int(cents):
        out += f" and {number_words(str(int(cents)))} cent{'' if int(cents) == 1 else 's'}"
    return out


def _clock(m: re.Match) -> str:
    hour, minute = int(m.group(1)), int(m.group(2))
    if hour > 23 or minute > 59:
        return m.group(0)
    if minute == 0:
        return f"{number_words(str(hour))} o'clock"
    return f"{number_words(str(hour))} {'oh ' if minute < 10 else ''}{number_words(str(minute))}"


def _mixed(m: re.Match) -> str:
    """A word with digits in it. "m1" and "sha256" carry one number, read as
    one; "9e2f94c" is a code, read a character at a time."""
    token = m.group(0)
    runs = re.findall(r"\d+|[A-Za-z]+", token)
    several = sum(r.isdigit() for r in runs) > 1
    out = []
    for r in runs:
        if not r.isdigit():
            out.append(" ".join(r) if several and len(r) <= 2 else r)
        else:
            out.append(_digits(r) if several else number_words(r))
    return " ".join(out)


_WORDS_FOR = (("e.g.", "for example"), ("i.e.", "that is"), ("&", " and "),
              ("%", " percent"), ("+", " plus "), ("=", " equals "), ("@", " at "),
              ("→", " to "), ("->", " to "), ("_", " "), ("~/", "home/"), ("~", " "))

_MONEY = re.compile(r"\$(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d\d))?(?!\.?\d)")
_VERSION = re.compile(r"(?<![\w.])\d+(?:\.\d+){2,}(?!\.\d)")
_DECIMAL = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)\.(\d+)(?!\.\d)")
_CLOCK = re.compile(r"(?<![\w.:])(\d{1,2}):(\d\d)(?![\w:]|\.\d)")
_ORDINAL = re.compile(r"(?<![\w.])(\d+)(?:st|nd|rd|th)\b")
_GROUPED = re.compile(r"(?<![\w.,])\d{1,3}(?:,\d{3})+(?![\w]|,\d)")
_MIXED = re.compile(r"\b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z\d]+\b")
_NUMBER = re.compile(r"\d+")
_UNIT = re.compile(r"(\d\.\d+)([A-Za-z])")
_DOT = re.compile(r"(?<=\w)\.(?=\w)")
_SLASH = re.compile(r"/(?=\w)")


def spoken(text: str) -> str:
    """`text` with its numbers and symbols written as words.

    Ordered from the most specific shape to the least, because each one is
    made of the ones after it: "$3.50" holds a decimal, a decimal holds two
    whole numbers. What is left by the end is plain runs of digits.
    """
    if not text:
        return ""
    for sign, words in _WORDS_FOR[:2]:
        text = text.replace(sign, words)
    # "1.5x", "0.97s": the unit is a word of its own once the number is.
    text = _UNIT.sub(r"\1 \2", text)
    text = _MONEY.sub(_money, text)
    text = _VERSION.sub(lambda m: " point ".join(number_words(p) for p in m.group(0).split(".")), text)
    text = _DECIMAL.sub(lambda m: f"{_whole(m.group(1))} point {_digits(m.group(2))}", text)
    text = _CLOCK.sub(_clock, text)
    text = _ORDINAL.sub(lambda m: _ordinal(m.group(1)), text)
    text = _GROUPED.sub(lambda m: _whole(m.group(0)), text)
    for sign, words in _WORDS_FOR[2:]:
        text = text.replace(sign, words)
    text = _DOT.sub(" dot ", text)
    text = _SLASH.sub(" slash ", text)
    text = _MIXED.sub(_mixed, text)
    text = _NUMBER.sub(lambda m: number_words(m.group(0)), text)
    return re.sub(r"\s+", " ", text).strip()


class SupertonicVoice:
    """One Supertonic voice: a speaker number over the shared model."""

    def __init__(self, voice: str, load=engine) -> None:
        if voice not in SUPERTONIC_VOICES:
            raise ValueError(f"{voice} is not a Supertonic voice")
        folder = supertonic_model()
        if folder is None:
            raise FileNotFoundError("the Supertonic model is not downloaded")
        self.sid = SUPERTONIC_VOICES[voice]
        self._engine = load(folder)
        self.config = _Config(self._engine.sample_rate)

    def synthesize(self, text: str, speed: float = 1.0):
        """Yield the audio for `text`, as Piper's synthesize() does.

        One chunk: the model renders a whole piece before it returns any of
        it, which is why Speaker hands it a sentence at a time.
        """
        samples, rate = self._engine.generate(spoken(text), self.sid, speed)
        if len(samples):
            yield _Chunk(to_int16(samples), rate)
