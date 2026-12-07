#!/usr/bin/env python3
"""Whether the main agent's wake phrase may follow its program's name.

The walkthrough plan (W3) names a fresh install's main agent after the
program that answers -- Claude, Codex, Gemini, Copilot, Antigravity -- and
lets the wake phrase follow ("hey claude") only for a name whose wake
accuracy has been measured and written in FINDINGS. This is that
measurement: the FINDINGS §23/§24 recipe (every installed Piper voice, -20
and -28 dBFS over -60 dBFS noise, 0.6s lead and 1.2s tail), scored through
the daemon's own Vosk path (the default engine) and its own sherpa-onnx
path, each candidate as the main phrase with no other agents, against
"hey computer" -- today's default -- on the same clips.

    ~/.local/share/agentvoice/venv/bin/python -I bench/wake_names.py OUT_DIR

Writes OUT_DIR/*.wav, OUT_DIR/manifest.json and OUT_DIR/results.json, and
prints one table per engine and the verdict.

The rule, fixed before the first run: a name passes on an engine when
  - it is detected in at least as many of its own clips as "hey computer"
    is in its own, less two (of 42), and
  - it false-wakes on no more of the shared negatives than "hey computer"
    does, plus two.
A name keeps its own phrase by default when it passes on Vosk, which a
fresh install uses, and on sherpa-onnx wherever sherpa's lexicon has it.
Synthesized speech is not a person in a room: like §22-24, these compare
phrases with each other, they are not detection rates.
"""
from __future__ import annotations

import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "daemon"))

from wake_clips import LEAD_S, LEVELS, MODELS, NOISE_DB, RATE, TAIL_S, rms_db, synth  # noqa: E402

CHUNK = 3200
BASELINE = "computer"
NAMES = ["claude", "codex", "gemini", "copilot"]
# Antigravity is in neither lexicon (Vosk small-en-us-0.15, sherpa zh-en
# en.phone), so "hey antigravity" cannot be listened for at all.
UNHEARABLE = ["antigravity"]

SAY = {"computer": "Computer", "claude": "Claude", "codex": "Codex",
       "gemini": "Gemini", "copilot": "Copilot"}


def positives(name: str) -> list[str]:
    n = SAY[name]
    return [f"Hey {n}", f"Hey {n}, what time is it", f"Hey {n}, open the browser"]


# Sound-alikes of each name, said with and without "hey"; then talk that
# starts with "hey" and talk that does not.
SOUNDALIKES = {
    "computer": ["Commuter", "Computation", "Competitor", "Hey commuter"],
    "claude": ["Cloud", "Clawed", "Applaud", "Claudia", "Hey cloud", "Hey Claudia"],
    "codex": ["Codecs", "Kodak", "Cortex", "Coda", "Hey code", "Hey Kodak"],
    "gemini": ["Jiminy", "Germany", "Jemima", "Gemma", "Hey Jimmy", "Hey Germany"],
    "copilot": ["Pilot", "Cop a lot", "Coconut", "Hey pilot", "Hey copy that", "Copy lot"],
}
SHARED = [
    "Hey", "Hey there", "Okay", "Sounds good", "Hey, how are you doing",
    "Hey, what time is it",
    "I think we should get lunch at noon and then go back to work.",
    "The weather is supposed to be cold and rainy all week.",
    "Can you send me that file when you get a chance?",
    "She said the meeting moved to Thursday afternoon.",
    "My sister bought a new car last weekend.",
    "We are going to need a bigger table for the party.",
]
PASS_DETECT_SLACK = 2
PASS_FALSE_SLACK = 2


def make(out: Path) -> list[dict]:
    from piper import PiperVoice
    out.mkdir(parents=True, exist_ok=True)
    texts: list[tuple[str, str]] = []
    for name in [BASELINE, *NAMES]:
        texts += [(t, name) for t in positives(name)]
    for words in SOUNDALIKES.values():
        texts += [(t, "") for t in words]
    texts += [(t, "") for t in SHARED]
    rng = np.random.default_rng(23)
    manifest = []
    for onnx in sorted(MODELS.glob("*.onnx")):
        voice = PiperVoice.load(str(onnx))
        vname = onnx.stem.replace("en_US-", "").replace("en_GB-", "gb-")
        for text, want in texts:
            speech = synth(voice, text)
            loud = np.flatnonzero(np.abs(speech) > 0.01)
            speech = speech[loud[0]:loud[-1] + 1]
            for level in LEVELS:
                s = speech * 10 ** ((level - rms_db(speech)) / 20)
                pad = lambda sec: np.zeros(int(sec * RATE), np.float32)  # noqa: E731
                x = np.concatenate([pad(LEAD_S), s, pad(TAIL_S)])
                x = x + rng.standard_normal(len(x)) * 10 ** (NOISE_DB / 20)
                pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
                slug = "".join(c if c.isalnum() else "_" for c in text.lower())[:40]
                fname = f"{vname}_{int(-level)}_{slug}.wav"
                with wave.open(str(out / fname), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(RATE)
                    w.writeframes(pcm.tobytes())
                manifest.append({"file": fname, "text": text, "want": want, "voice": vname,
                                 "level": level, "speech_s": round(len(s) / RATE, 2)})
        print(f"  {vname}: done", flush=True)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def load(out: Path, manifest: list[dict]):
    for m in manifest:
        with wave.open(str(out / m["file"])) as w:
            yield m, w.readframes(w.getnframes())


def feed(pipe, pcm: bytes, wake_listen, reset) -> str:
    reset()
    for i in range(0, len(pcm), CHUNK * 2):
        frame = pcm[i:i + CHUNK * 2]
        if pipe.feed_wake(frame, wake_listen.frame_db(frame)):
            return pipe.heard_phrase
    return ""


class Cfg(dict):
    def get_str(self, k): return str(self[k])
    def get_int(self, k): return int(self[k])
    def agents(self): return []


def vosk_pipe(phrase: str):
    """The daemon's Vosk wake path as wake_bench.run_vosk builds it: gate -38,
    confidence 0.70, the shipped defaults."""
    import vosk
    import wake_listen
    vosk.SetLogLevel(-1)
    pipe = object.__new__(wake_listen.Pipeline)
    pipe._vosk, pipe._model = vosk, None
    pipe.phrase, pipe._oww = phrase, None
    pipe._choose_names([])
    pipe.threshold_db = -38.0
    pipe.wake_gate_db = -38.0           # micThresholdDb's default; adaptiveGate is off
    pipe.min_loud_frames = max(1, 600 // wake_listen.CHUNK_MS)
    pipe.wake_confidence = 0.70
    pipe.refractory_ms, pipe._log_speech = 2000, False

    def reset():
        pipe._reset_wake()
        pipe._refractory_until, pipe._loud_frames = 0.0, 0
    return pipe, reset


def sherpa_pipe(phrase: str):
    """The daemon's sherpa path, the installed model, threshold 0.15 (the
    shipped sherpaThresholdPct). None when the phrase falls back to Vosk."""
    import vosk
    import wake_listen
    vosk.SetLogLevel(-1)
    pipe = object.__new__(wake_listen.Pipeline)
    pipe._oww = pipe._sherpa = pipe._model = None
    pipe._vosk = vosk                   # what a fallback to Vosk builds with
    pipe._partials = "auto"
    pipe.refractory_ms, pipe._log_speech = 2000, False
    pipe._build_wake(Cfg(phrase=phrase, sherpaThresholdPct=15), "sherpa")
    if pipe._sherpa is None:
        return None, None

    def reset():
        pipe._sherpa.listen_for(pipe._sherpa.phrases, pipe._sherpa.threshold)
        pipe._refractory_until = 0.0
    return pipe, reset


def score(out: Path, manifest: list[dict], engine: str) -> dict:
    import wake_listen
    table = {}
    for name in [BASELINE, *NAMES]:
        phrase = f"hey {name}"
        pipe, reset = (vosk_pipe if engine == "vosk" else sherpa_pipe)(phrase)
        if pipe is None:
            table[name] = None
            print(f"  {engine} {phrase}: not in the lexicon, falls back", flush=True)
            continue
        hits = pos = false = neg = 0
        false_on: dict[str, int] = {}
        t0 = time.process_time()
        for m, pcm in load(out, manifest):
            heard = feed(pipe, pcm, wake_listen, reset)
            if m["want"] == name:
                pos += 1
                hits += bool(heard)
            elif m["want"] == "":
                neg += 1
                if heard:
                    false += 1
                    false_on[m["text"]] = false_on.get(m["text"], 0) + 1
            # Another candidate's own clips are not counted against this one:
            # each install has one main phrase.
        table[name] = {"hits": hits, "pos": pos, "false": false, "neg": neg, "false_on": false_on,
                       "cpu_s": round(time.process_time() - t0, 1)}
        print(f"  {engine} {phrase}: {hits}/{pos} detected, {false}/{neg} false", flush=True)
    return table


def verdict(results: dict) -> dict:
    out = {}
    for name in NAMES:
        ok = True
        why = []
        for engine, table in results.items():
            base, row = table[BASELINE], table[name]
            if row is None:
                why.append(f"{engine}: not in its lexicon (falls back to Vosk)")
                continue
            d_ok = row["hits"] >= base["hits"] - PASS_DETECT_SLACK
            f_ok = row["false"] <= base["false"] + PASS_FALSE_SLACK
            if not (d_ok and f_ok):
                ok = False
            why.append(f"{engine}: {row['hits']}/{row['pos']} vs {base['hits']}/{base['pos']}, "
                       f"false {row['false']} vs {base['false']}"
                       + ("" if d_ok and f_ok else " -- FAILS"))
        out[name] = {"passes": ok, "why": why}
    for name in UNHEARABLE:
        out[name] = {"passes": False, "why": ["in neither lexicon: cannot be listened for"]}
    return out


def main() -> None:
    out = Path(sys.argv[1])
    # The clips are the slow part: made once, scored as often as needed.
    made = out / "manifest.json"
    manifest = json.loads(made.read_text()) if made.exists() else make(out)
    print(f"{len(manifest)} clips", flush=True)
    results = {"vosk": score(out, manifest, "vosk"), "sherpa": score(out, manifest, "sherpa")}
    v = verdict(results)
    (out / "results.json").write_text(json.dumps({"results": results, "verdict": v}, indent=1))
    for name, r in v.items():
        print(f"{name}: {'hey ' + name if r['passes'] else 'hey computer'}  ({'; '.join(r['why'])})")


if __name__ == "__main__":
    main()
