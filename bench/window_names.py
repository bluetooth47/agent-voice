#!/usr/bin/env python3
"""Whether each agent's name is found inside an open window (M7a, M7b).

Inside an open-mic or follow-up window the wake engine is not fed (F7 of the
multi-agent plan): a name moves the sentence only when `crew.route()` finds
it at the start of Whisper's transcript. A name Whisper writes differently is
not a name, and the whole sentence goes to whoever the window was for. This
measures, for each configured name and each window kind, how often "NAME,
sentence" comes out of the daemon's own window path so that route() finds
the name, and keeps what was written every time it did not.

    PY="env HF_HUB_OFFLINE=1 $HOME/.local/share/agentvoice/venv/bin/python -I -B"
    $PY bench/window_names.py OUT_DIR                     # synthetic, seed 0
    $PY bench/window_names.py --seed 1 OUT_DIR2           # another draw
    $PY bench/window_names.py --prompt wake OUT_DIR       # same clips, no names

Writes OUT_DIR/*.wav, OUT_DIR/manifest.json and OUT_DIR/results.json (or
results-wake.json), and prints one row per name per window kind.

    $PY bench/window_names.py --soundalikes OUT_DIR3          # the cost side
    $PY bench/window_names.py --soundalikes --prompt wake OUT_DIR3

makes SOUNDALIKES (whole utterances that sound like a name: "Sorta.",
"Hey, so what now?") in both window kinds instead, and prints per phrase
how often route() found a name, bare (moves the floor) or with words
(sent to that agent), into results-soundalikes-PROMPT.json.

`--prompt` chooses which of the daemon's two capture prompts each clip is
transcribed with, both through `Daemon.new_capture_utterance`: `window`
(the default) is what an open-mic or follow-up window has had since M7b,
the agents' names (`Daemon.window_names`) ahead of the vocabulary; `wake`
is what a wake-word capture still gets, and what every window got before
M7b -- the vocabulary and nothing else -- so it is the "before" column.

The person's own voice, which is the measurement that counts:

    $PY bench/window_names.py --record REC                # opens the microphone
    $PY bench/window_names.py --corpus REC OUT
    $PY bench/window_names.py --corpus REC --prompt wake OUT

`--record` first records the room alone (about five quiet seconds), then
asks for each name in each window kind (`--per-kind`, 20) and twelve
sentences with no name, Enter to start and stop; it can be stopped and
resumed. Any corpus works with `--corpus`: a manifest.json of {"file",
"name", "kind"} beside 16 kHz mono int16 WAVs, "name" "" for none, and
{"file", "room": true} for the room. The gate is the room's level plus the
margin, as the adaptive gate learns it; with no room recording it is the
fixed `micThresholdDb`, or give `--room-db`.

What is the daemon's, and what is not:

- The names, the transcription model and every timing are read from the
  person's settings through `runtime.Config` (read only): the main agent's
  wake phrase and each enabled extra agent's name, `model`, the gate
  (`micThresholdDb`, `adaptiveGate`, `gateMarginDb`), `trailingSilenceMs`,
  `quickEndMs`, `minUtteranceMs`, `maxUtteranceMs`.
- Both window kinds transcribe through the same path, so both use it here:
  `Daemon.new_capture_utterance(kind)` -> `Pipeline.new_utterance(names)` --
  `eager.Utterance` over `Pipeline.transcribe_piece`, i.e. faster-whisper
  `model` on the CPU, int8, four threads, beam 1, language "en", the
  agents' names (`Daemon.window_names`, over the agents as the settings
  name them), the vocabulary file and the transcript so far as the prompt
  -- built by `Pipeline._load_whisper`, the daemon's own loader. Frames are judged by `Daemon.voiced` and the turn is ended by
  `Daemon.turn_ended`, the loop's own methods; the transcript goes through
  `as_prompt` and then `crew.route` over every name, as `_send()` does.
- What differs between the kinds is when speech starts. A follow-up window
  opens as a reply ends, so the answer starts 0-0.6 s in; an open-mic window
  is already waiting, so speech starts 0.6-4 s in. `Utterance` keeps only
  400 ms in front of the first loud frame, so the difference reaching
  Whisper is how much room it has before the name.
- Not the daemon's: the clock. Frames are fed as fast as Whisper allows, so
  before a quick end is judged the piece sent at the pause is waited for, as
  if Whisper had finished within `quickEndMs` of it -- base.en on a piece of
  a few seconds takes a few hundred milliseconds here.

Piper's synthesis is random (its VITS noise is unseeded), so every run is a
new draw of the corpus, seed or no seed: compare runs, never replay one.

Synthesized speech (every installed Piper voice) over white noise is not a
person in a room. A pass here says Whisper can write the name when it is
said the way Piper says it; a fail is a real fail: the name was said
plainly, with its ordinary phonemes, and Whisper wrote something else.

The rule, fixed before the first run (plan M7a): a name passes when route()
finds it, with something left to send, in at least 19 of 20 clips -- 95%,
rounded up for larger counts -- in BOTH window kinds. Nothing is averaged
over names.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import wave
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True          # nothing written in the tree

import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "daemon"))

from wake_clips import MODELS, RATE, rms_db, synth  # noqa: E402

FRAME = 3200                              # wake_listen.CHUNK: 200 ms at 16 kHz
PASS_FRACTION = 19 / 20

#: Said in both kinds, so the kinds differ only in the window, not the words.
SENTENCES = [
    "{n}, what's the status of the build?",
    "{n}, can you look at the failing test in the settings page?",
    "{n}, go ahead and commit that.",
]

#: (speech dBFS RMS, white noise dBFS): the §22-24 recipe's two levels over
#: -60, and the quieter one over a louder room.
CONDITIONS = [(-20.0, -60.0), (-28.0, -60.0), (-28.0, -45.0)]

#: Whole utterances that sound like a name, or open like one (M7b review
#: round 1). With the names in the prompt Whisper may write the name itself
#: -- "Sort of." as "Sora." When this was measured a bare name moved the
#: floor (and with open mic off opened that agent's window); since 4f746fe
#: a bare name inside a window moves nothing. "Sora, yeah." is sent to Sora
#: either way. Said in BOTH window kinds, scored with and without the prompt:
#: the cost side of M7b, which the nameless set above did not measure.
SOUNDALIKES = [
    "Sort of.",
    "Sorta.",
    "Sort of, yeah.",
    "Hey, so what now?",
    "Hazy.",
    "Though.",
    "Say.",
    "Did you know?",
    "June.",
    "Sorry.",
    "You know.",
    "See you.",
]

#: Seconds of room before the first word, per window kind.
ONSET = {"open": (0.6, 4.0), "followup": (0.0, 0.6)}

RATES = (0.9, 1.0, 1.1)                   # Piper length_scale: a little faster/slower

#: The room on its own, recorded first by --record; see room_level().
ROOM_FILE = "room.wav"

#: No name at all, several opening on a word one of the misses was written
#: as. A name found in one of these sends the sentence to the wrong agent:
#: the cost side of anything that makes a name easier to find.
NEGATIVES = [
    "What's the status of the build?",
    "So, go ahead and commit that.",
    "Do you know what's the status of the build?",
    "Okay, can you look at the failing test in the settings page?",
    "Feel free to commit that.",
    "June is when the next release goes out.",
]


# --------------------------------------------------------------- settings --

def settings() -> dict:
    """What the daemon would read, through its own reader. Writes nothing."""
    import runtime
    cfg = runtime.Config()
    main = " ".join(cfg.get_str("phrase").lower().split())
    extras = [a["name"] for a in cfg.agents()]
    return {
        "source": cfg.source,
        "names": [main, *extras],
        "main": main,
        "model": cfg.get_str("model"),
        "engine": cfg.get_str("engine"),
        "fixed_db": float(cfg.get_int("micThresholdDb")),
        "adaptive": cfg.get_bool("adaptiveGate"),
        "margin_db": float(cfg.get_int("gateMarginDb")),
        "trailing_ms": cfg.get_int("trailingSilenceMs"),
        "quick_end_ms": cfg.get_int("quickEndMs"),
        "min_utterance_ms": cfg.get_int("minUtteranceMs"),
        "max_utterance_ms": cfg.get_int("maxUtteranceMs"),
        "sherpa_pct": cfg.get_int("sherpaThresholdPct"),
    }


def gate_for(s: dict, noise_db: float) -> float:
    """The capture gate once the adaptive floor has learned this room: the
    floor (white noise: every frame sits at its level) plus the margin,
    inside noise_floor's bounds -- `NoiseFloor.gate`'s arithmetic."""
    import noise_floor as nf
    if not s["adaptive"]:
        return s["fixed_db"]
    margin = max(nf.MARGIN_MIN, min(nf.MARGIN_MAX, s["margin_db"]))
    return max(nf.GATE_MIN_DB, min(nf.GATE_MAX_DB, noise_db + margin))


# ------------------------------------------------------------------ clips --

def make(out: Path, s: dict, manifest: list[dict] | None = None, seed: int = 0,
         soundalikes: bool = False) -> list[dict]:
    """Every clip not yet in `manifest`: each name in each window kind, then
    the negatives -- or, with `soundalikes`, each of SOUNDALIKES in each
    window kind and nothing else. Written as it goes; the manifest is saved
    at the end."""
    from piper import PiperVoice
    from piper.config import SynthesisConfig
    out.mkdir(parents=True, exist_ok=True)
    manifest = list(manifest or [])
    have_pos = any(m["name"] for m in manifest)
    have_neg = any(not m["name"] for m in manifest)
    tail_s = s["trailing_ms"] / 1000 + 1.0
    for onnx in sorted(MODELS.glob("*.onnx")):
        voice = PiperVoice.load(str(onnx))
        vname = onnx.stem.replace("en_US-", "").replace("en_GB-", "gb-")
        jobs = []
        if soundalikes:
            jobs += [("", si, text, kind) for si, text in enumerate(SOUNDALIKES)
                     for kind in ONSET]
        elif not have_pos:
            jobs += [(name, si, sentence.format(n=name.title()), kind)
                     for name in s["names"] for si, sentence in enumerate(SENTENCES)
                     for kind in ONSET]
        if not have_neg and not soundalikes:
            jobs += [("", si, text, "open") for si, text in enumerate(NEGATIVES)]
        for name, si, text, kind in jobs:
            # One generator per clip, seeded by what it is: adding the
            # negatives later leaves every positive clip as it was.
            rng = np.random.default_rng(_seed(vname, name, si, kind,
                                              *(["alike"] if soundalikes else []),
                                              *([seed] if seed else [])))
            for speech_db, noise_db in CONDITIONS:
                rate = float(rng.choice(RATES))
                x = synth_rate(voice, text, rate, SynthesisConfig)
                loud = np.flatnonzero(np.abs(x) > 0.01)
                x = x[loud[0]:loud[-1] + 1]
                x = x * 10 ** ((speech_db - rms_db(x)) / 20)
                onset = float(rng.uniform(*ONSET[kind]))
                pad = lambda sec: np.zeros(int(sec * RATE), np.float32)  # noqa: E731
                y = np.concatenate([pad(onset), x, pad(tail_s)])
                y = y + rng.standard_normal(len(y)) * 10 ** (noise_db / 20)
                pcm = (np.clip(y, -1, 1) * 32767).astype(np.int16)
                stem = "alike" if soundalikes else (name.replace(' ', '_') or 'none')
                fname = (f"{stem}_{kind}_{vname}_s{si}"
                         f"_{int(-speech_db)}_{int(-noise_db)}.wav")
                with wave.open(str(out / fname), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(RATE)
                    w.writeframes(pcm.tobytes())
                manifest.append({
                    "file": fname, "name": name, "kind": kind, "text": text,
                    "voice": vname, "speech_db": speech_db, "noise_db": noise_db,
                    "rate": rate, "onset_s": round(onset, 2),
                    "speech_s": round(len(x) / RATE, 2), "synthetic": True,
                    **({"soundalike": True} if soundalikes else {})})
        print(f"  {vname}: done", flush=True)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def _seed(*parts) -> int:
    import zlib
    return zlib.crc32("|".join(map(str, parts)).encode())


def synth_rate(voice, text: str, rate: float, SynthesisConfig) -> np.ndarray:
    if rate == 1.0:
        return synth(voice, text)
    raw = b"".join(c.audio_int16_bytes for c in
                   voice.synthesize(text, syn_config=SynthesisConfig(length_scale=rate)))
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    src = getattr(voice.config, "sample_rate", 22050)
    if src != RATE:
        n = int(round(len(x) * RATE / src))
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return x


def record(out: Path, s: dict, per_kind: int, device: int | None) -> None:
    """Record the person's own corpus: each name in each window kind,
    `per_kind` times, then the negatives. Resumable: a clip already on disk
    is kept. Enter starts and stops each one, as bench/record.py does."""
    sys.path.insert(0, str(HERE))
    from record import check_level, record_one    # opens sounddevice
    out.mkdir(parents=True, exist_ok=True)
    made = out / "manifest.json"
    manifest = json.loads(made.read_text()) if made.exists() else []
    have = {m["file"] for m in manifest}
    how = {"followup": "start talking the moment you press Enter, as if "
                       "answering a reply that just ended",
           "open": "press Enter, wait a second or two, then talk"}
    if ROOM_FILE not in have:
        # The room on its own, once: what the adaptive gate would have
        # learned while the window waited. A clip cannot stand in for it --
        # a follow-up clip starts with a word and has almost no quiet in it.
        print("\n  First the room: Enter, then stay quiet for about five seconds "
              "(as you sit to talk), then Enter.")
        try:
            input("  Enter to start... ")
            print("  \033[31m● recording the room\033[0m — Enter to stop.", end="", flush=True)
            dur = record_one(out / ROOM_FILE, device)
        except (KeyboardInterrupt, EOFError):
            print("\n  Stopped.")
            return
        print(f"\r  saved {ROOM_FILE} ({dur:.1f}s){' ' * 30}\n")
        manifest.append({"file": ROOM_FILE, "room": True})
        made.write_text(json.dumps(manifest, indent=1))
    todo = []
    for name in s["names"]:
        for kind in ONSET:
            for k in range(per_kind):
                text = SENTENCES[k % len(SENTENCES)].format(n=name.title())
                todo.append((f"{name.replace(' ', '_')}_{kind}_{k:02d}.wav", name, kind, text))
    todo += [(f"none_open_{k:02d}.wav", "", "open", t) for k, t in enumerate(NEGATIVES * 2)]
    todo = [t for t in todo if t[0] not in have]
    print(f"\n  {len(todo)} to record. Enter starts, Enter stops; each line says when"
          f" to start talking, and after the last word wait a moment before Enter."
          f" Ctrl-C stops; run again to carry on.\n")
    for i, (fname, name, kind, text) in enumerate(todo, 1):
        print(f"  [{i}/{len(todo)}]  {kind}: {how[kind]}")
        print(f"  \033[1m{text}\033[0m")
        try:
            input("  Enter to start... ")
            print("  \033[31m● recording\033[0m — Enter to stop.", end="", flush=True)
            dur = record_one(out / fname, device)
        except (KeyboardInterrupt, EOFError):
            print("\n  Stopped.")
            break
        warning = check_level(out / fname)
        print(f"\r  {'! ' + warning if warning else 'saved'} {fname} ({dur:.1f}s){' ' * 20}\n")
        manifest.append({"file": fname, "name": name, "kind": kind, "text": text,
                         "voice": "recorded", "synthetic": False})
        made.write_text(json.dumps(manifest, indent=1))


# ----------------------------------------------------------- the window ---

def whisper_pipe(s: dict):
    """A Pipeline holding only what a window's transcription touches, the
    model built by the daemon's own loader."""
    import wake_listen
    pipe = object.__new__(wake_listen.Pipeline)
    pipe._whisper = None
    pipe._pool = None
    pipe._vocab = wake_listen.load_vocab()
    pipe._load_whisper(s["model"])
    pipe.trailing_ms = s["trailing_ms"]
    pipe.quick_end_ms = s["quick_end_ms"]
    pipe.max_utterance_ms = s["max_utterance_ms"]
    return pipe


def daemon_for(pipe, s: dict, heard: list[str]):
    """The daemon's own two methods that decide a capture's prompt
    (`Daemon.new_capture_utterance`, `Daemon.window_names`), over the agents
    `reconcile_crew` would build from these settings: the main agent named
    by the wake phrase, and an extra agent for each configured name the wake
    engine can hear (`heard`, from `hearable`) -- reconcile_crew builds no
    other. Nothing else of a Daemon is needed, so nothing else is built."""
    import wake_listen
    from crew import Persona
    d = SimpleNamespace(pipe=pipe, WINDOW_KINDS=wake_listen.Daemon.WINDOW_KINDS)
    d._main = Persona(s["main"])
    d.crew = {n: Persona(n, {"id": n, "name": n, "label": n.title()})
              for n in s["names"][1:] if n in heard}
    d.personas = lambda: wake_listen.Daemon.personas(d)
    d._window_agents = lambda: wake_listen.Daemon._window_agents(d)
    d.window_names = lambda: wake_listen.Daemon.window_names(d)
    d.new_capture_utterance = lambda kind: wake_listen.Daemon.new_capture_utterance(d, kind)
    return d


def window(d, pcm: bytes, s: dict, gate_db: float, kind: str) -> dict:
    """One window, frame by frame, as the run loop's capture branch does it:
    voiced -> Utterance.add -> turn_ended, then finish() and as_prompt().
    `kind` is the capture's, as the run loop passes it ("open", "followup",
    or "wake" for the prompt without names)."""
    import wake_listen
    from speech_text import as_prompt
    pipe = d.pipe
    loop = SimpleNamespace(pipe=pipe, _chime_until=0.0)
    pipe.threshold_db = gate_db
    utt = d.new_capture_utterance(kind)
    now = 0.0
    heard, last_voice, spoke_at = False, 0.0, 0.0
    ended_at = None
    frames = [pcm[i:i + FRAME * 2] for i in range(0, len(pcm), FRAME * 2)]
    voiced_after_end = False
    for i, frame in enumerate(frames):
        if ended_at is not None:
            # Audio the person was still saying after the turn ended: the
            # loop would have opened a new window for it.
            if wake_listen.Daemon.voiced(loop, wake_listen.frame_db(frame)):
                voiced_after_end = True
            continue
        now += 0.2
        voiced = wake_listen.Daemon.voiced(loop, wake_listen.frame_db(frame))
        if voiced:
            if not heard:
                spoke_at = now
            heard, last_voice = True, now
        utt.add(frame, voiced)
        if not heard:
            continue
        quiet_ms = (now - last_voice) * 1000
        spoken_ms = (now - spoke_at) * 1000
        if quiet_ms >= pipe.quick_end_ms and utt._pending is not None:
            utt._pending[1].result()      # see the docstring: the clock
        if spoken_ms < pipe.max_utterance_ms and not wake_listen.Daemon.turn_ended(
                loop, quiet_ms, utt):
            continue
        ended_at = i
    if not heard:
        utt.abandon()
        return {"text": "", "outcome": "nothing heard", "split": False, "parts": 0}
    audio_ms = (ended_at + 1 if ended_at is not None else len(frames)) * 200
    if audio_ms < s["min_utterance_ms"]:
        utt.abandon()
        return {"text": "", "outcome": "too short", "split": False, "parts": 0}
    raw, _ = utt.finish()
    return {"text": as_prompt(raw), "split": voiced_after_end, "parts": utt.parts}


def judge(text: str, want: str, names: list[str], split: bool) -> tuple[str, str, str]:
    """(outcome, route's name, what was left) -- route() exactly as _send()
    calls it, over every agent's name."""
    from crew import route
    got, rest = route(text, {n: n for n in names})
    if not want:
        return ("clean" if not got else "false name"), got, rest
    if not text:
        return "nothing written", got, rest
    if got == want and rest and not split:
        return "found", got, rest
    if got == want and not rest:
        return "name only", got, rest       # "(only a name — nothing to send)"
    if got == want:
        return "split", got, rest           # the rest went to a new window
    if got:
        return "another agent", got, rest
    return "no name", got, rest


# ----------------------------------------------- the wake engine, beside --

def wake_pipe(s: dict, engine: str):
    """The person's names in a wake engine built by the daemon's own
    `Pipeline._build_wake`: its `names` are the extra agents it can hear,
    which are the only ones `reconcile_crew` builds."""
    import vosk
    import wake_listen
    vosk.SetLogLevel(-1)
    names = s["names"]

    class Cfg(dict):
        def get_str(self, k): return str(self[k])
        def get_int(self, k): return int(self[k])
        def get_bool(self, k): return bool(self.get(k))
        def agents(self): return [{"name": n} for n in names[1:]]

    pipe = object.__new__(wake_listen.Pipeline)
    pipe._oww = pipe._sherpa = pipe._model = None
    pipe._vosk = vosk
    pipe._partials = "auto"
    pipe.refractory_ms, pipe._log_speech = 2000, False
    pipe._build_wake(Cfg(phrase=names[0], sherpaThresholdPct=s["sherpa_pct"]), engine)
    return pipe


def hearable(s: dict) -> tuple[list[str], dict]:
    """(names the person's wake engine hears, {name: why not} for the rest)."""
    p = wake_pipe(s, s["engine"])
    return list(getattr(p, "names", []) or []), dict(getattr(p, "unheard", {}) or {})


def sherpa_pipe(s: dict):
    """The installed keyword spotter on every name at the person's threshold:
    whether M7b's in-window spot would even hear the name. Raw spotter output
    -- the wake decision's second stage is not run. None without sherpa.

    The "either" column (found, or spotted) counts a spotted miss as
    delivered: plan rule 3 applied inside a window. Under rule 4 as written
    -- an in-window spot the transcript does not bear out sends nothing --
    such a clip is dropped instead, and only "found" is delivered."""
    pipe = wake_pipe(s, "sherpa")
    if pipe._sherpa is None:
        return None
    return pipe


def spot(pipe, pcm: bytes) -> str:
    import wake_listen
    pipe._sherpa.listen_for(pipe._sherpa.phrases, pipe._sherpa.threshold)
    pipe._refractory_until = 0.0
    for i in range(0, len(pcm), FRAME * 2):
        frame = pcm[i:i + FRAME * 2]
        if pipe.feed_wake(frame, wake_listen.frame_db(frame)):
            return pipe.heard_phrase
    return ""


# ---------------------------------------------------------------- scoring --

def load(out: Path, m: dict) -> bytes:
    with wave.open(str(out / m["file"])) as w:
        return w.readframes(w.getnframes())


def room_level(src: Path, manifest: list[dict], s: dict, override: float | None):
    """The room level a recorded corpus is gated against, and where it came
    from: --room-db if given; else the room recording `--record` makes
    first, taken the way NoiseFloor takes an idle stream (the median frame);
    else the fixed `micThresholdDb` gate, which is what the daemon uses
    before its floor has learned the room. Never the clip itself: a
    follow-up clip starts with speech, so its own quiet frames are too few
    to say what the room is, and the gate would rise into the voice."""
    import noise_floor
    import wake_listen
    if override is not None:
        return override, "--room-db"
    room = next((m for m in manifest if m.get("room")), None)
    if room is not None:
        pcm = load(src, room)
        levels = sorted(wake_listen.frame_db(pcm[i:i + FRAME * 2])
                        for i in range(0, len(pcm) - FRAME * 2 + 1, FRAME * 2))
        if levels:
            return levels[min(len(levels) - 1, int(noise_floor.PERCENTILE * len(levels)))], room["file"]
    return None, "no room recording: the fixed gate"


def needed(n: int) -> int:
    return math.ceil(PASS_FRACTION * n)


def score(out: Path, manifest: list[dict], s: dict, with_spot: bool,
          prompt: str = "window", room_db: float | None = None) -> list[dict]:
    heard, unheard = hearable(s)
    print(f"wake engine {s['engine']} hears {heard or 'no extra agent'}"
          + (f"; not {unheard}" if unheard else ""), flush=True)
    d = daemon_for(whisper_pipe(s), s, heard)
    print(f"window prompt names: {d.window_names()}", flush=True)
    sp = sherpa_pipe(s) if with_spot else None
    rows = []
    t0 = time.perf_counter()
    for k, m in enumerate(manifest):
        pcm = load(out, m)
        if "noise_db" in m:
            gate = gate_for(s, m["noise_db"])
        elif room_db is not None:
            gate = gate_for(s, room_db)
        else:
            gate = s["fixed_db"]
        w = window(d, pcm, s, gate, m["kind"] if prompt == "window" else "wake")
        if "outcome" in w:
            outcome, got, rest = w["outcome"], "", ""
        else:
            # route() over the agents _send() would offer it: the built ones.
            outcome, got, rest = judge(w["text"], m["name"],
                                       [q.name for q in d.personas() if q.name], w["split"])
        row = {**m, "gate_db": gate, "transcript": w["text"], "parts": w["parts"],
               "outcome": outcome, "routed_to": got, "rest": rest}
        if sp is not None:
            row["spotted"] = spot(sp, pcm)
        rows.append(row)
        if (k + 1) % 40 == 0:
            print(f"  {k + 1}/{len(manifest)} ({time.perf_counter() - t0:.0f}s)", flush=True)
    return rows


def table(rows: list[dict], s: dict) -> dict:
    out = {}
    for name in s["names"]:
        per = {}
        for kind in ONSET:
            mine = [r for r in rows if r["name"] == name and r["kind"] == kind]
            found = sum(r["outcome"] == "found" for r in mine)
            misses = [{"transcript": r["transcript"], "outcome": r["outcome"],
                       "routed_to": r["routed_to"], "voice": r.get("voice", ""),
                       "speech_db": r.get("speech_db"), "noise_db": r.get("noise_db")}
                      for r in mine if r["outcome"] != "found"]
            spotted = (sum(r.get("spotted") == name for r in mine)
                       if mine and "spotted" in mine[0] else None)
            per[kind] = {"found": found, "clips": len(mine), "needed": needed(len(mine)),
                         "passes": bool(mine) and found >= needed(len(mine)),
                         "misses": misses, "spotted": spotted}
        out[name] = {"kinds": per, "passes": all(v["passes"] for v in per.values())}
    neg = [r for r in rows if not r["name"]]
    out[""] = {"clips": len(neg),
               "false": [{"transcript": r["transcript"], "routed_to": r["routed_to"],
                          "voice": r.get("voice", "")} for r in neg if r["outcome"] == "false name"],
               "spotted": [{"text": r.get("text", ""), "spotted": r["spotted"],
                            "voice": r.get("voice", "")}
                           for r in neg if r.get("spotted")]}
    return out


def alike_table(rows: list[dict], out: Path, prompt: str, s: dict) -> None:
    """Per sound-alike phrase and window kind: how often route() found a
    name in it, and what the daemon would then do -- a bare name sends
    nothing, and when this was measured moved the floor to that agent
    (with open mic off, opened its window); since 4f746fe a bare name
    inside a window moves nothing either (`_bare_name`). A name with words
    after it sends those words to that agent and moves the floor (`_send`,
    `address_floor`)."""
    (out / f"results-soundalikes-{prompt}.json").write_text(
        json.dumps({"settings": s, "prompt": prompt, "rows": rows}, indent=1))
    print(f"\nprompt: {prompt}")
    print(f"{'phrase':22} {'window':9} {'routed':>7}  {'bare':>5}  {'with words':>10}  written")
    for text in SOUNDALIKES:
        for kind in ONSET:
            mine = [r for r in rows if r.get("text") == text and r["kind"] == kind]
            routed = [r for r in mine if r["routed_to"]]
            bare = sum(1 for r in routed if not r["rest"])
            got = sorted({f"{r['transcript']!r} -> {r['routed_to']}" for r in routed})
            print(f"{text:22} {kind:9} {len(routed):>3}/{len(mine):<3}  {bare:>5}  "
                  f"{len(routed) - bare:>10}  {'; '.join(got)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path, nargs="?", help="where clips and results go")
    ap.add_argument("--corpus", type=Path, help="score recordings from here instead")
    ap.add_argument("--no-spot", action="store_true", help="skip the wake-engine column")
    ap.add_argument("--record", type=Path, metavar="DIR",
                    help="record your own corpus into DIR (opens the microphone), then stop")
    ap.add_argument("--per-kind", type=int, default=20, help="with --record: clips per name per kind")
    ap.add_argument("--device", type=int, default=None, help="with --record: input device")
    ap.add_argument("--room-db", type=float, default=None,
                    help="with --corpus: the room's level in dBFS, instead of its room.wav")
    ap.add_argument("--seed", type=int, default=0,
                    help="another draw of rates, onsets and noise (same voices and words); "
                         "Piper is random itself, so even one seed is a new draw")
    ap.add_argument("--soundalikes", action="store_true",
                    help="make and score SOUNDALIKES (whole phrases that sound like a "
                         "name) in both window kinds, instead of the names")
    ap.add_argument("--prompt", choices=("window", "wake"), default="window",
                    help="window: each clip's window prompt, names first (the daemon "
                         "since M7b); wake: the wake-word capture's, no names (every "
                         "window before M7b)")
    a = ap.parse_args()
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    s = settings()
    print(f"names {s['names']}  model {s['model']}  settings from {s['source']}", flush=True)
    if a.record:
        record(a.record, s, a.per_kind, a.device)
        return
    if a.out is None:
        ap.error("OUT is needed unless --record is given")
    room_db = None
    if a.corpus:
        src = a.corpus
        manifest = json.loads((src / "manifest.json").read_text())
        room_db, room_from = room_level(src, manifest, s, a.room_db)
        manifest = [m for m in manifest if not m.get("room")]
        for m in manifest:
            m.setdefault("synthetic", False)
        print(f"room: {'%.1f dBFS' % room_db if room_db is not None else '--'} ({room_from}),"
              f" gate {gate_for(s, room_db) if room_db is not None else s['fixed_db']:.1f} dBFS",
              flush=True)
    else:
        src = a.out
        made = a.out / "manifest.json"
        manifest = json.loads(made.read_text()) if made.exists() else []
        if a.soundalikes:
            if not any(m.get("soundalike") for m in manifest):
                manifest = make(a.out, s, [], a.seed, soundalikes=True)
        elif not (any(m["name"] for m in manifest) and any(not m["name"] for m in manifest)):
            manifest = make(a.out, s, manifest, a.seed)
    print(f"{len(manifest)} clips", flush=True)
    rows = score(src, manifest, s, with_spot=not a.no_spot,
                 prompt=a.prompt, room_db=room_db)
    if a.soundalikes:
        alike_table(rows, a.out, a.prompt, s)
        return
    t = table(rows, s)
    a.out.mkdir(parents=True, exist_ok=True)
    result = a.out / ("results.json" if a.prompt == "window" else "results-wake.json")
    result.write_text(json.dumps({"settings": s, "prompt": a.prompt,
                                  "table": t, "rows": rows}, indent=1))
    neg = t.pop("")
    print(f"\nprompt: {'the window capture, names first (M7b)' if a.prompt == 'window' else 'the wake-word capture: vocabulary only (every window before M7b)'}")
    print(f"{'name':10} {'window':9} {'found':>9}  {'spotted':>8}  {'either':>7}  verdict")
    for name, r in t.items():
        for kind, v in r["kinds"].items():
            mine = [x for x in rows if x["name"] == name and x["kind"] == kind]
            sp = "--" if v["spotted"] is None else f"{v['spotted']}/{v['clips']}"
            either = ("--" if v["spotted"] is None else
                      str(sum(x["outcome"] == "found" or x.get("spotted") == name for x in mine)))
            print(f"{name:10} {kind:9} {v['found']:>4}/{v['clips']:<4}  {sp:>8}  {either:>7}  "
                  + ("no clips" if not v["clips"] else
                     f"{'pass' if v['passes'] else 'FAIL'} (needs {v['needed']})"))
        print(f"{'':10} -> {'passes' if r['passes'] else 'FAILS'}")
    print(f"\nno name said: {len(neg['false'])}/{neg['clips']} routed to an agent by the "
          f"transcript, {len(neg['spotted'])}/{neg['clips']} spotted by the wake engine")
    for f in neg["false"]:
        print(f"  [-> {f['routed_to']}] {f['transcript']!r}  ({f['voice']})")
    for f in neg["spotted"]:
        print(f"  [spotted {f['spotted']}] {f['text']!r}  ({f['voice']})")
    for name, r in t.items():
        for kind, v in r["kinds"].items():
            if v["misses"]:
                print(f"\n{name} / {kind}: what was written when route() did not find it")
                for mm in v["misses"]:
                    level = (f", {mm['speech_db']:.0f}/{mm['noise_db']:.0f} dB"
                             if mm.get("noise_db") is not None else "")
                    print(f"  [{mm['outcome']}{' -> ' + mm['routed_to'] if mm['routed_to'] else ''}]"
                          f" {mm['transcript']!r}  ({mm.get('voice', '')}{level})")


if __name__ == "__main__":
    main()
