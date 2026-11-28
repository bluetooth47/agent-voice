#!/usr/bin/env python3
"""Record the few seconds of each voice that samples/ holds.

The Voice page plays samples/<voice>.ogg for a voice that is not downloaded,
so it can be heard before 60 to 130MB is fetched for it. This is what makes
those files, and the only thing that should:

    ~/.local/share/agentvoice/venv/bin/python bench/render-samples.py
    ~/.local/share/agentvoice/venv/bin/python bench/render-samples.py ryan-high en_GB-alba-medium

With no names it records every voice Settings.qml offers. Run it again when a
voice is added there; tests/test_voice_samples.py fails until samples/ and the
offered list agree.

Each voice is rendered from a model whose sha256 matches models.lock: one
already on this machine is checked against the lock before it is used, and
the rest are fetched by voices.fetch, which checks them itself. Everything
fetched goes to a scratch folder and is deleted again, a voice at a time, so
recording all of them costs about 2GB of download and never more than one
voice of disk. The real library is read and never written.

The speech goes through runtime.Speaker's own pieces and options, so a
recording is what the daemon would say in that voice, at normal speed. It is
stored as Opus at 48 kbit/s, which is why the lot is about 2MB rather than
the 17MB the same audio is as WAV.

Needs the install's Python: piper, sherpa-onnx for the Supertonic voices, and
PyAV, which writes the files and which the daemon reads them back with.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BITRATE = 48000
OFFERED = re.compile(r'value: "((?:[a-z]{2}_[A-Z]{2}-)?[a-z][a-z0-9_]*-(?:x_low|low|medium|high))"')


def offered() -> list[str]:
    seen: list[str] = []
    for v in OFFERED.findall((ROOT / "Settings.qml").read_text()):
        if v not in seen:
            seen.append(v)
    return seen


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def encode(pcm: bytes, rate: int, dest: Path) -> None:
    """Write 16-bit mono `pcm` at `rate` to `dest` as Ogg Opus."""
    import av
    import numpy as np
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}")
    try:
        with av.open(str(tmp), "w", format="ogg") as box:
            stream = box.add_stream("libopus", rate=48000)
            stream.bit_rate = BITRATE
            stream.layout = "mono"
            samples = np.frombuffer(pcm, dtype=np.int16).reshape(1, -1)
            frame = av.AudioFrame.from_ndarray(samples, format="s16", layout="mono")
            frame.sample_rate = rate
            for packet in stream.encode(frame):
                box.mux(packet)
            for packet in stream.encode(None):
                box.mux(packet)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def main(argv: list[str]) -> int:
    names = argv or offered()
    unknown = [v for v in names if v not in offered()]
    if unknown:
        print(f"not offered on the Voice page: {', '.join(unknown)}", file=sys.stderr)
        return 2

    real = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    real_piper = real / "agentvoice/models/piper"
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cache.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="agentvoice-samples.", dir=cache))
    # Before anything of the daemon's is imported: paths.py reads it once.
    os.environ["XDG_DATA_HOME"] = str(scratch)
    sys.path.insert(0, str(ROOT / "daemon"))
    sys.dont_write_bytecode = True
    import voices
    from paths import SUPERTONIC_MODEL, is_supertonic, voice_stem
    from runtime import Speaker

    piper = scratch / "agentvoice/models/piper"
    piper.mkdir(parents=True)
    _, hashes = voices.lock()
    out = ROOT / "samples"
    out.mkdir(exist_ok=True)
    failed: list[str] = []
    try:
        for voice in names:
            mine: list[Path] = []
            try:
                if is_supertonic(voice):
                    if voices.fetch_supertonic() != 0:
                        raise RuntimeError("the Supertonic model did not arrive")
                else:
                    files = [f"{voice_stem(voice)}.onnx", f"{voice_stem(voice)}.onnx.json"]
                    mine = [piper / n for n in files]
                    have = all((real_piper / n).is_file() and n in hashes
                               and sha256(real_piper / n) == hashes[n] for n in files)
                    if have:
                        for n in files:
                            os.symlink(real_piper / n, piper / n)
                    elif voices.fetch(voice) != 0:
                        raise RuntimeError("the voice did not arrive")
                sp = Speaker(voice)
                if sp.substituted_for or sp.name != voice:
                    raise RuntimeError(f"Speaker loaded {sp.name} instead")
                pcm = bytearray()
                for piece in sp.pieces(voices.PREVIEW):
                    for chunk in sp._voice.synthesize(piece, **sp._opts()):
                        pcm += chunk.audio_int16_bytes
                seconds = len(pcm) / 2 / sp._rate
                if not 4 <= seconds <= 20:
                    raise RuntimeError(f"{seconds:.1f}s of audio, which is not the preview")
                encode(bytes(pcm), sp._rate, out / f"{voice}.ogg")
                size = (out / f"{voice}.ogg").stat().st_size
                print(f"recorded {voice}: {seconds:.1f}s at {sp._rate}Hz, {size // 1024}KB",
                      flush=True)
            except Exception as e:  # noqa: BLE001 -- one voice failing is reported, the rest go on
                failed.append(voice)
                print(f"FAILED {voice}: {str(e) or type(e).__name__}", flush=True)
            finally:
                for f in mine:
                    f.unlink(missing_ok=True)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if failed:
        print(f"{len(failed)} not recorded: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"{len(names)} recorded into {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
