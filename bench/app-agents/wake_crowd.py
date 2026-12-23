#!/usr/bin/env python3
"""How false wakes grow with the number of wake phrases listened for.

    ~/.local/share/agentvoice/venv/bin/python -I -B bench/app-agents/wake_crowd.py OUT_DIR

Not from recorded speech: there is none on this machine (bench/corpus/wav is
empty and nothing else holds ordinary talk), so this is the FINDINGS
§22-§24 and §61 recipe instead -- every installed Piper voice, speech at -20
and -28 dBFS over -60 dBFS noise, 0.6 s before and 1.2 s after -- scored
through the daemon's own Vosk wake path (wake_names.vosk_pipe: gate -38 dBFS,
confidence 0.70, the shipped defaults), with "hey computer" as the main
phrase and N extra agent names listened for beside it, N = 0, 1, 2, 4, 8, 16,
32, the names added in a fixed order.

Negatives are ordinary talk that names nobody: the corpus prompts
(bench/corpus/prompts.txt) and §61's shared sentences. A false wake is any
phrase firing on one. Positives check that the main phrase and the first
agent name are still heard as the list grows. Synthesized speech is not a
person in a room: the numbers compare list sizes with each other.

Writes OUT_DIR/*.wav, OUT_DIR/manifest.json, and prints the table; with
--json FILE also writes the results there.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(BENCH.parent / "daemon"))

from wake_clips import LEAD_S, LEVELS, MODELS, NOISE_DB, RATE, TAIL_S, rms_db, synth  # noqa: E402
from wake_names import SHARED, feed, vosk_pipe  # noqa: E402

MAIN = "hey computer"
#: Agent names in the order they are added. Plain one-word names of the kind
#: people give agents, the three specialists first.
NAMES = ["sora", "finder", "scout", "sketch", "hazel", "lyra", "atlas", "nova", "echo", "iris",
         "felix", "oscar", "ruby", "milo", "luna", "jasper", "pixel", "archie", "willow", "maple",
         "otto", "penny", "rex", "ivy", "leo", "max", "sage", "quinn", "remy", "wren", "cora",
         "ella", "hugo", "ada", "zoe", "kai", "nora", "ezra"]
SIZES = (0, 1, 2, 4, 8, 16, 32)


def negatives() -> list[str]:
    lines = []
    for ln in (BENCH / "corpus/prompts.txt").read_text().splitlines():
        if ln.startswith("#") or "|" not in ln:
            continue
        lines.append(ln.split("|", 2)[2].strip())
    return lines + [s for s in SHARED if s not in lines]


def positives() -> list[tuple[str, str]]:
    return [("Hey computer", MAIN), ("Hey computer, what time is it", MAIN),
            ("Sora", "sora"), ("Sora, what time is it", "sora")]


def make(out: Path) -> list[dict]:
    from piper import PiperVoice
    out.mkdir(parents=True, exist_ok=True)
    texts = [(t, "") for t in negatives()] + positives()
    rng = np.random.default_rng(61)
    manifest = []
    for onnx in sorted(MODELS.glob("*.onnx")):
        voice = PiperVoice.load(str(onnx))
        vname = onnx.stem.replace("en_US-", "").replace("en_GB-", "gb-")
        for i, (text, want) in enumerate(texts):
            speech = synth(voice, text)
            loud = np.flatnonzero(np.abs(speech) > 0.01)
            speech = speech[loud[0]:loud[-1] + 1]
            for level in LEVELS:
                s = speech * 10 ** ((level - rms_db(speech)) / 20)
                pad = np.zeros(int(LEAD_S * RATE), np.float32)
                tail = np.zeros(int(TAIL_S * RATE), np.float32)
                x = np.concatenate([pad, s, tail])
                x = x + rng.standard_normal(len(x)) * 10 ** (NOISE_DB / 20)
                pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
                fname = f"{vname}_{int(-level)}_{i:02d}.wav"
                with wave.open(str(out / fname), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(RATE)
                    w.writeframes(pcm.tobytes())
                manifest.append({"file": fname, "text": text, "want": want, "voice": vname,
                                 "level": level})
        print(f"  {vname}: done", flush=True)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def score(out: Path, manifest: list[dict]) -> list[dict]:
    import wake_listen
    clips = []
    for m in manifest:
        with wave.open(str(out / m["file"])) as w:
            clips.append((m, w.readframes(w.getnframes())))
    rows = []
    for n in SIZES:
        pipe, reset = vosk_pipe(MAIN)
        pipe._choose_names(NAMES[:n + 6])        # spare names for any Vosk cannot hear
        pipe.names = pipe.names[:n]
        heard_names = list(pipe.names)
        neg = false = 0
        pos = {MAIN: [0, 0], "sora": [0, 0]}
        fired_on: dict[str, int] = {}
        t0 = time.process_time()
        for m, pcm in clips:
            got = feed(pipe, pcm, wake_listen, reset)
            if m["want"]:
                if m["want"] == MAIN or m["want"] in heard_names:
                    pos[m["want"]][1] += 1
                    pos[m["want"]][0] += got == m["want"]
                continue
            neg += 1
            if got:
                false += 1
                fired_on[got] = fired_on.get(got, 0) + 1
        rows.append({"names": n, "listened": heard_names, "negatives": neg, "false": false,
                     "fired_on": fired_on,
                     "main_heard": pos[MAIN], "first_name_heard": pos["sora"],
                     "cpu_s": round(time.process_time() - t0, 1)})
        print(f"  {n:>2} names: {false}/{neg} false wakes {fired_on or ''}; main "
              f"{pos[MAIN][0]}/{pos[MAIN][1]}, sora {pos['sora'][0]}/{pos['sora'][1]}", flush=True)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--json", type=Path, default=None)
    a = ap.parse_args()
    manifest_file = a.out / "manifest.json"
    manifest = json.loads(manifest_file.read_text()) if manifest_file.exists() else make(a.out)
    rows = score(a.out, manifest)
    print("\n| agent names listened for | false wakes on ordinary talk | which fired | "
          "\"hey computer\" heard | \"sora\" heard |")
    print("|---|---|---|---|---|")
    for r in rows:
        fired = ", ".join(f"{k} {v}" for k, v in sorted(r["fired_on"].items())) or "-"
        sora = (f"{r['first_name_heard'][0]}/{r['first_name_heard'][1]}"
                if r["first_name_heard"][1] else "-")
        print(f"| {r['names']} | {r['false']}/{r['negatives']} | {fired} | "
              f"{r['main_heard'][0]}/{r['main_heard'][1]} | {sora} |")
    if a.json:
        a.json.write_text(json.dumps({"date": time.strftime("%Y-%m-%d"), "engine": "vosk",
                                      "voices": len(list(MODELS.glob("*.onnx"))),
                                      "rows": rows}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
