#!/usr/bin/env python3
"""Childify one shard of a video: same people, clothes and scene, child-like faces.

Runs ONLY on GitHub Actions (owner forbids local rendering).
Per frame, for each detected face:
  * head/face region gently magnified (child head proportion)
  * eyes enlarged (local warp around detected eyes)
  * cheeks rounded / jaw softened (lower-face warp + smoothing)
  * skin smoothed inside the face ellipse, rosy cheeks added
Clothes, background and audio are untouched. No face -> frame passes through.
Optional cartoonize pass (OpenCV stylization + edges) after childify.
"""
import argparse
import json
import math
import os
import subprocess
import sys

import cv2
import numpy as np


# ---------------------------------------------------------------- download
def download(url, workdir):
    out = os.path.join(workdir, "source.%(ext)s")
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-f", "bv*[height<=720]+ba/b[height<=720]/b",
        "--merge-output-format", "mp4",
        "--no-playlist", "-o", out, url,
    ]
    subprocess.run(cmd, check=True)
    for name in sorted(os.listdir(workdir)):
        if name.startswith("source."):
            return os.path.join(workdir, name)
    raise RuntimeError("yt-dlp produced no file")


def probe(path):
    cmd = ["ffprobe", "-v", "quiet", "-print_format", "json",
           "-show_streams", "-show_format", path]
    info = json.loads(subprocess.check_output(cmd))
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    return int(video["width"]), int(video["height"]), has_audio, float(info["format"]["duration"])


# ---------------------------------------------------------------- detection
class FaceTracker:
    """Haar face+eye detection with temporal smoothing to avoid jitter."""

    def __init__(self):
        base = cv2.data.haarcascades
        self.face = cv2.CascadeClassifier(base + "haarcascade_frontalface_default.xml")
        self.eye = cv2.CascadeClassifier(base + "haarcascade_eye.xml")
        self.tracks = []  # list of dicts {box: np.array float, eyes: [...], miss: int}

    def update(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        h, w = gray.shape
        scale = 640.0 / max(w, 1) if w > 640 else 1.0
        small = cv2.resize(gray, None, fx=scale, fy=scale) if scale < 1 else gray
        min_size = max(28, int(min(h, w) * 0.05 * scale))
        boxes = self.face.detectMultiScale(
            small, scaleFactor=1.12, minNeighbors=5,
            minSize=(min_size, min_size))
        detected = []
        for (x, y, bw, bh) in boxes:
            box = np.array([x / scale, y / scale, bw / scale, bh / scale], dtype=np.float64)
            detected.append(box)
        # match to existing tracks (nearest centre), smooth with EMA
        used = set()
        for box in detected:
            centre = box[:2] + box[2:] / 2
            best, best_d = None, 1e18
            for i, tr in enumerate(self.tracks):
                if i in used:
                    continue
                tc = tr["box"][:2] + tr["box"][2:] / 2
                d = float(np.linalg.norm(centre - tc))
                if d < best_d:
                    best, best_d = i, d
            if best is not None and best_d < max(box[2], box[3]):
                tr = self.tracks[best]
                tr["box"] = 0.55 * tr["box"] + 0.45 * box
                tr["miss"] = 0
                used.add(best)
            else:
                self.tracks.append({"box": box, "eyes": [], "miss": 0})
                used.add(len(self.tracks) - 1)
        for i, tr in enumerate(self.tracks):
            if i not in used:
                tr["miss"] += 1
        self.tracks = [t for t in self.tracks if t["miss"] <= 4]
        # eyes per track (upper half of face)
        for tr in self.tracks:
            x, y, bw, bh = [int(v) for v in tr["box"]]
            x, y = max(x, 0), max(y, 0)
            roi = gray[y:y + int(bh * 0.62), x:x + bw]
            eyes = []
            if roi.size:
                found = self.eye.detectMultiScale(
                    roi, scaleFactor=1.15, minNeighbors=6,
                    minSize=(max(10, bw // 9), max(10, bw // 9)))
                for (ex, ey, ew, eh) in sorted(found, key=lambda e: e[0])[:2]:
                    eyes.append((x + ex + ew / 2.0, y + ey + eh / 2.0,
                                 max(ew, eh) * 0.62))
            if eyes:
                tr["eyes"] = eyes
            elif not tr["eyes"]:
                # anatomical fallback: eyes at 38% height, 32%/68% width
                tr["eyes"] = [(x + bw * 0.32, y + bh * 0.38, bw * 0.11),
                              (x + bw * 0.68, y + bh * 0.38, bw * 0.11)]
        return self.tracks


# ---------------------------------------------------------------- warp
def childify_frame(frame, tracks):
    if not tracks:
        return frame
    h, w = frame.shape[:2]
    # displacement field: for each output pixel, source = p + disp(p)
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32),
                         np.arange(h, dtype=np.float32))
    disp_x = np.zeros((h, w), dtype=np.float32)
    disp_y = np.zeros((h, w), dtype=np.float32)

    def magnify(cx, cy, radius, strength):
        """Pull source samples toward (cx,cy): magnifies that region."""
        dx = xs - cx
        dy = ys - cy
        r2 = dx * dx + dy * dy
        fall = np.exp(-r2 / (2.0 * radius * radius))
        k = strength * fall
        disp_x[:] -= dx * k
        disp_y[:] -= dy * k

    for tr in tracks:
        x, y, bw, bh = tr["box"]
        cx, cy = x + bw / 2.0, y + bh / 2.0
        # bigger head proportion: gentle magnification over whole head area
        magnify(cx, cy - bh * 0.08, max(bw, bh) * 0.78, 0.16)
        # rounder cheeks: magnify both cheek zones
        magnify(cx - bw * 0.30, cy + bh * 0.16, bw * 0.34, 0.13)
        magnify(cx + bw * 0.30, cy + bh * 0.16, bw * 0.34, 0.13)
        # softer/shorter jaw: pull lower-face samples upward slightly
        dx = xs - cx
        dy = ys - (cy + bh * 0.42)
        fall = np.exp(-(dx * dx / (2 * (bw * 0.42) ** 2)
                        + dy * dy / (2 * (bh * 0.30) ** 2)))
        disp_y[:] += bh * 0.045 * fall
        # bigger eyes
        for (ex, ey, er) in tr["eyes"]:
            magnify(ex, ey, er * 1.9, 0.30)

    map_x = (xs + disp_x).astype(np.float32)
    map_y = (ys + disp_y).astype(np.float32)
    warped = cv2.remap(frame, map_x, map_y, cv2.INTER_LINEAR,
                       borderMode=cv2.BORDER_REPLICATE)

    # skin smoothing + rosy cheeks inside face ellipses
    smooth = cv2.bilateralFilter(warped, 9, 55, 55)
    smooth = cv2.bilateralFilter(smooth, 9, 55, 55)
    mask = np.zeros((h, w), dtype=np.float32)
    blush = np.zeros_like(warped)
    for tr in tracks:
        x, y, bw, bh = tr["box"]
        cx, cy = int(x + bw / 2), int(y + bh / 2)
        cv2.ellipse(mask, (cx, cy), (int(bw * 0.52), int(bh * 0.56)),
                    0, 0, 360, 1.0, -1)
        for side in (-1, 1):
            bx = int(cx + side * bw * 0.31)
            by = int(cy + bh * 0.17)
            cv2.ellipse(blush, (bx, by), (int(bw * 0.17), int(bh * 0.11)),
                        0, 0, 360, (120, 110, 235), -1)  # BGR rosy pink
    mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=max(3.0, w * 0.006))
    m = (mask * 0.5)[:, :, None]
    out = (warped * (1 - m) + smooth * m).astype(np.uint8)
    blush = cv2.GaussianBlur(blush, (0, 0), sigmaX=max(4.0, w * 0.010))
    b = (blush.astype(np.float32) / 255.0) * 0.28
    out = np.clip(out.astype(np.float32) * (1 - b)
                  + blush.astype(np.float32) * b, 0, 255).astype(np.uint8)
    return out


def cartoonize(frame):
    styled = cv2.stylization(frame, sigma_s=60, sigma_r=0.45)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray = cv2.medianBlur(gray, 5)
    edges = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                  cv2.THRESH_BINARY, 9, 9)
    edges = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
    return cv2.bitwise_and(styled, edges)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=0.0,
                    help="0 = to end of video")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--fps", type=float, default=10.0)
    ap.add_argument("--cartoonize", action="store_true")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    workdir = os.path.dirname(os.path.abspath(args.out)) or "."
    os.makedirs(workdir, exist_ok=True)
    src = download(args.url, workdir)
    width, height, has_audio, total = probe(src)
    # even dimensions for x264
    width -= width % 2
    height -= height % 2

    span = (total - args.start) if args.duration <= 0 else min(
        args.duration, total - args.start)
    seg_len = span / args.shards
    seg_start = args.start + seg_len * args.shard
    print(f"shard {args.shard}/{args.shards}: {seg_start:.2f}s + {seg_len:.2f}s "
          f"@ {args.fps}fps {width}x{height} cartoonize={args.cartoonize}",
          flush=True)

    decode = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-ss", f"{seg_start:.3f}", "-i", src,
         "-t", f"{seg_len:.3f}", "-vf", f"fps={args.fps},scale={width}:{height}",
         "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        stdout=subprocess.PIPE)
    encode_cmd = ["ffmpeg", "-y", "-v", "error",
                  "-f", "rawvideo", "-pix_fmt", "bgr24",
                  "-s", f"{width}x{height}", "-r", str(args.fps), "-i", "-"]
    if has_audio:
        encode_cmd += ["-ss", f"{seg_start:.3f}", "-t", f"{seg_len:.3f}",
                       "-i", src, "-map", "0:v", "-map", "1:a",
                       "-c:a", "aac", "-shortest"]
    encode_cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                   "-pix_fmt", "yuv420p", args.out]
    encode = subprocess.Popen(encode_cmd, stdin=subprocess.PIPE)

    tracker = FaceTracker()
    frame_bytes = width * height * 3
    count = faces_seen = 0
    while True:
        raw = decode.stdout.read(frame_bytes)
        if len(raw) < frame_bytes:
            break
        frame = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3).copy()
        tracks = tracker.update(frame)
        if tracks:
            faces_seen += 1
            frame = childify_frame(frame, tracks)
        if args.cartoonize:
            frame = cartoonize(frame)
        encode.stdin.write(frame.tobytes())
        count += 1
        if count % 100 == 0:
            print(f"  {count} frames, faces in {faces_seen}", flush=True)
    decode.wait()
    encode.stdin.close()
    encode.wait()
    if encode.returncode != 0 or count == 0:
        raise SystemExit(f"encode failed rc={encode.returncode} frames={count}")
    print(f"done: {count} frames -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
