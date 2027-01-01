"""Stands in for transcription: nothing is ever recorded, so nothing is asked."""


class WhisperModel:
    def __init__(self, *_a, **_k):
        pass

    def transcribe(self, *_a, **_k):
        return iter(()), None
