#!/usr/bin/env python3
"""Mix khayal2 v2: voice segments at scene starts + synthesized war drums.
Drums are generated here (no copyrighted audio). Famous sounds are attached
by the owner from Instagram's own audio library at publish time.
"""
import math, os, random, struct, subprocess, wave

BASE = os.path.dirname(os.path.abspath(__file__))
DUR = 73.0
STARTS = [0.25, 7.25, 14.25, 26.25, 34.25, 46.25, 55.25, 61.25]

def synth_drums(path, dur=DUR, sr=44100):
    """Taiko-style war drums: deep sine drops on beats, noise ticks, risers
    before scene hits. Fully synthesized, licence-free."""
    rng = random.Random(3)
    n = int(dur * sr)
    buf = [0.0] * n
    def hit(t0, freq, amp, decay=0.32):
        i0 = int(t0 * sr)
        ln = int(decay * sr)
        for i in range(ln):
            if i0 + i >= n:
                break
            p = i / ln
            f = freq * (1 - 0.45 * p)
            buf[i0 + i] += amp * math.exp(-4.5 * p) * math.sin(2 * math.pi * f * i / sr)
            buf[i0 + i] += amp * 0.25 * math.exp(-9 * p) * rng.uniform(-1, 1)
    bpm = 132
    beat = 60 / bpm
    t = 0.0
    while t < dur:
        bar = int(t / (beat * 4))
        hit(t, 62, 0.85)                       # downbeat boom
        hit(t + beat, 74, 0.4)
        hit(t + beat * 2, 58, 0.7)
        hit(t + beat * 3, 74, 0.4)
        hit(t + beat * 3.5, 88, 0.3, 0.18)
        if bar % 2 == 1:
            hit(t + beat * 1.5, 96, 0.28, 0.16)
        t += beat * 4
    for hit_t in (0.8, 7.1, 14.1, 26.1, 30.5, 34.1, 60.1):  # scene impacts
        hit(hit_t, 48, 1.0, 0.55)
    peak = max(abs(v) for v in buf) or 1
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
        frames = b"".join(struct.pack("<h", int(max(-1, min(1, v / peak * 0.92)) * 32767))
                           for v in buf)
        wf.writeframes(frames)

def main():
    drums = os.path.join(BASE, "drums.wav")
    synth_drums(drums)
    inputs = ["-i", os.path.join(BASE, "silent.mp4")]
    for i in range(1, 9):
        inputs += ["-i", os.path.join(BASE, "audio", f"seg{i}.mp3")]
    inputs += ["-i", drums]
    filters = []
    for i, s in enumerate(STARTS, 1):
        ms = int(s * 1000)
        filters.append(f"[{i}:a]aresample=44100,adelay={ms}|{ms}[a{i}]")
    filters.append("".join(f"[a{i}]" for i in range(1, 9)) +
                   "amix=inputs=8:duration=longest:normalize=0[narr]")
    filters.append(f"[9:a]aresample=44100,volume=0.34,atrim=0:{DUR},"
                   f"afade=t=out:st={DUR-2.5}:d=2.5[mus]")
    filters.append("[narr][mus]amix=inputs=2:duration=longest:normalize=0,"
                   "alimiter=limit=0.95[aout]")
    out = os.path.join(BASE, "khayal2v2-final.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", *inputs,
           "-filter_complex", ";".join(filters),
           "-map", "0:v", "-map", "[aout]",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", "-shortest", out]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True)
    print(out, os.path.getsize(out))

if __name__ == "__main__":
    main()
