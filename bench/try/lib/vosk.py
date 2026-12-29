"""Stands in for the wake word engine: it never hears anything."""


def SetLogLevel(_level):
    pass


class Model:
    def __init__(self, *_a, **_k):
        pass


class KaldiRecognizer:
    def __init__(self, *_a, **_k):
        pass

    def SetWords(self, _on):
        pass

    def Reset(self):
        pass

    def AcceptWaveform(self, _pcm):
        return False

    def Result(self):
        return "{}"

    PartialResult = FinalResult = Result
