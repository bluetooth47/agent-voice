"""A word a voice cannot say. One "dot" turned the rest of a sentence into
gibberish in the ryan voices, file names included; found by transcribing what
was rendered, which needs the models, so here only the respelling is held."""
import sys
import types

import pytest

import runtime

DOT = "ɹˈʌntaɪm dˈɑːt pˈaɪ"


def speaker(monkeypatch, tmp_path, voice, sentence=None):
    """A Speaker whose Piper voice phonemizes to `sentence` (the dot by default)."""
    if sentence is None:
        sentence = [list(DOT), list("dˈɑːktɚ")]

    class Fake:
        config = types.SimpleNamespace(sample_rate=22050, length_scale=1.0)

        def phonemize(self, text):
            return [list(s) for s in sentence]
    monkeypatch.setitem(sys.modules, "piper", types.SimpleNamespace(
        PiperVoice=types.SimpleNamespace(load=lambda path: Fake())))
    monkeypatch.setattr(runtime, "piper_voices", lambda: tmp_path)
    (tmp_path / f"{runtime.voice_stem(voice)}.onnx").write_text("")
    return runtime.Speaker(voice)


#: espeak's phonemes for the words that garbled ryan-high, with the glide mark
#: ʲ between two vowels, and "Sora" which never had one. Copied once from
#: ryan-high's own phonemizer (PiperVoice.phonemize on each word), because the
#: voice is not on the bare runner. The test checks the replacement, not the
#: voice: that the voice writes these is the measurement in the report.
GLIDE_WORDS = {
    "Theo": "θˈiːʲoʊ",
    "video": "vˈɪdɪʲoʊ",
    "audio": "ˈɔːdɪʲˌoʊ",
    "real": "ɹˈiːʲəl",
    "being": "bˈiːʲɪŋ",
    "see all": "sˈiːʲ ˈɔːl",
    "three agents": "θɹˈiːʲ ˈeɪdʒənts",
    "radio": "ɹˈeɪdɪʲˌoʊ",
}
NO_GLIDE = "sˈɔːɹə"     # Sora


def phonemes_of(monkeypatch, tmp_path, voice, text):
    sp = speaker(monkeypatch, tmp_path, voice, sentence=[list(text)])
    return "".join("".join(s) for s in sp._voice.phonemize("x"))


@pytest.mark.parametrize("voice", ["ryan-high", "ryan-medium"])
def test_a_ryan_voice_is_never_given_the_stressed_dot(monkeypatch, tmp_path, voice):
    first, second = speaker(monkeypatch, tmp_path, voice)._voice.phonemize("x")
    assert "".join(first) == DOT.replace("dˈɑːt", "dˌɑːt")
    assert "".join(second) == "dˈɑːktɚ"     # only that word


def test_another_voice_is_left_alone(monkeypatch, tmp_path):
    first, _ = speaker(monkeypatch, tmp_path, "lessac-medium")._voice.phonemize("x")
    assert "".join(first) == DOT


#: The one sound that is removed outright: the glide mark ryan-high garbles
#: at. Nothing reads a phoneme's position or count against the text (Piper
#: maps the list straight to ids), so a shorter list is safe for this one.
REMOVED = {"\u02b2"}


def test_a_replacement_keeps_the_length_except_a_removed_mark():
    for pairs in runtime.MISSPOKEN.values():
        assert all(len(old) == len(new) or (old in REMOVED and new == "")
                   for old, new in pairs)


@pytest.mark.parametrize("word", sorted(GLIDE_WORDS))
def test_ryan_high_loses_the_glide_mark_in_the_listed_words(monkeypatch, tmp_path, word):
    got = phonemes_of(monkeypatch, tmp_path, "ryan-high", GLIDE_WORDS[word])
    assert got == GLIDE_WORDS[word].replace("\u02b2", "")
    assert "\u02b2" not in got


def test_ryan_high_keeps_the_other_marks_and_words_without_it(monkeypatch, tmp_path):
    assert phonemes_of(monkeypatch, tmp_path, "ryan-high", NO_GLIDE) == NO_GLIDE
    assert phonemes_of(monkeypatch, tmp_path, "ryan-high", "θˈiːʲoʊ") == "θˈiːoʊ"  # ˈ and ː stay


def test_ryan_high_removes_every_glide_mark_in_a_row(monkeypatch, tmp_path):
    assert phonemes_of(monkeypatch, tmp_path, "ryan-high", "aʲʲa") == "aa"


def test_ryan_high_gets_the_dot_respelling_and_the_glide_removal(monkeypatch, tmp_path):
    sp = speaker(monkeypatch, tmp_path, "ryan-high",
                 sentence=[list("ɹˈʌntaɪm dˈɑːt θˈiːʲoʊ")])
    first, = sp._voice.phonemize("x")
    assert "".join(first) == "ɹˈʌntaɪm dˌɑːt θˈiːoʊ"


@pytest.mark.parametrize("voice", ["ryan-medium", "ryan-low"])
def test_the_other_ryan_voices_keep_the_glide_mark(monkeypatch, tmp_path, voice):
    for word in ("Theo", "see all"):
        assert phonemes_of(monkeypatch, tmp_path, voice, GLIDE_WORDS[word]) == GLIDE_WORDS[word]


def test_another_voice_keeps_the_glide_mark(monkeypatch, tmp_path):
    assert phonemes_of(monkeypatch, tmp_path, "lessac-medium", GLIDE_WORDS["Theo"]) \
        == GLIDE_WORDS["Theo"]
