#!/usr/bin/env python3
import json, os, subprocess

BASE = os.path.dirname(os.path.abspath(__file__))
durations = json.load(open(os.path.join(BASE, "timings.json")))["durations"]
GAP = 0.22
starts, t = [], 0.15
for d in durations:
    starts.append(t)
    t += d + GAP
total = t + 0.7
SPEED = 1.12

inputs = ["-i", os.path.join(BASE, "silent.mp4")]
for i in range(1, 10):
    inputs += ["-i", os.path.join(BASE, "audio", f"seg{i}.mp3")]
inputs += ["-stream_loop", "-1", "-i", os.path.join(BASE, "music.mp3")]

filters = []
for i, s in enumerate(starts, 1):
    ms = int(s * 1000)
    filters.append(f"[{i}:a]aresample=44100,adelay={ms}|{ms}[a{i}]")
filters.append("".join(f"[a{i}]" for i in range(1, 10)) +
               "amix=inputs=9:duration=longest:normalize=0[narr]")
filters.append(f"[10:a]aresample=44100,volume=0.13,atrim=0:{total:.2f},"
               f"afade=t=out:st={max(0,total-2.5):.2f}:d=2.5[mus]")
filters.append("[narr][mus]amix=inputs=2:duration=longest:normalize=0,"
               f"atempo={SPEED},alimiter=limit=0.95[aout]")
filters.append(f"[0:v]setpts=PTS/{SPEED}[vout]")

out = os.path.join(BASE, "khayal2-final.mp4")
cmd = ["ffmpeg", "-y", "-loglevel", "error", *inputs,
       "-filter_complex", ";".join(filters),
       "-map", "[vout]", "-map", "[aout]",
       "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
print(" ".join(cmd))
subprocess.run(cmd, check=True)
print(out, os.path.getsize(out), "total", total, "final", total / SPEED)
