"""A word a voice cannot say. One "dot" turned the rest of a sentence into
gibberish in the ryan voices, file names included; found by transcribing what
was rendered, which needs the models, so here only the respelling is held."""
import sys
import types

import pytest

import runtime

DOT = "ɹˈʌntaɪm dˈɑːt pˈaɪ"


def speaker(monkeypatch, tmp_path, voice):
    class Fake:
        config = types.SimpleNamespace(sample_rate=22050, length_scale=1.0)

        def phonemize(self, text):
            return [list(DOT), list("dˈɑːktɚ")]
    monkeypatch.setitem(sys.modules, "piper", types.SimpleNamespace(
        PiperVoice=types.SimpleNamespace(load=lambda path: Fake())))
    monkeypatch.setattr(runtime, "piper_voices", lambda: tmp_path)
    (tmp_path / f"{runtime.voice_stem(voice)}.onnx").write_text("")
    return runtime.Speaker(voice)


@pytest.mark.parametrize("voice", ["ryan-high", "ryan-medium"])
def test_a_ryan_voice_is_never_given_the_stressed_dot(monkeypatch, tmp_path, voice):
    first, second = speaker(monkeypatch, tmp_path, voice)._voice.phonemize("x")
    assert "".join(first) == DOT.replace("dˈɑːt", "dˌɑːt")
    assert "".join(second) == "dˈɑːktɚ"     # only that word


def test_another_voice_is_left_alone(monkeypatch, tmp_path):
    first, _ = speaker(monkeypatch, tmp_path, "lessac-medium")._voice.phonemize("x")
    assert "".join(first) == DOT


def test_a_replacement_keeps_the_length():
    for pairs in runtime.MISSPOKEN.values():
        assert all(len(old) == len(new) for old, new in pairs)
