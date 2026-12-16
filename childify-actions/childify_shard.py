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

Modes:
  warp  fast OpenCV warp (default)
  sam   quality: SAM (yuval-alaluf/SAM, MIT) StyleGAN age transformation,
        identity-preserving. Per-face target age maps apparent age (OpenCV
        age-net) linearly into [--age-min, --age-max] (default 5..13):
        apparent 20 -> age_min, apparent 70 -> age_max, clamped, so young
        characters become ~5-6 and elders ~12-13, relative age differences
        preserved. --age-min == --age-max keeps the fixed --target-age
        override for every face. Runs in-runner on CPU: clone of SAM
        + sam_ffhq_aging.pt checkpoint + dlib 68-landmark FFHQ alignment,
        transformed face blended back with a feathered mask so clothes,
        background and hair edges stay original. --keyframe-every N runs SAM
        only every Nth frame and re-warps the cached face onto the moving
        head in between, making CPU feasible.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys

import cv2
import numpy as np


# ---------------------------------------------------------------- download
def drive_file_id(url):
    """Return Google Drive file id for drive:<id> / drive.google.com URLs."""
    url = url.strip()
    if url.startswith("drive:"):
        return url[len("drive:"):].strip() or None
    if "drive.google.com" in url:
        m = re.search(r"/d/([A-Za-z0-9_-]+)", url) or re.search(
            r"[?&]id=([A-Za-z0-9_-]+)", url)
        return m.group(1) if m else None
    return None


def download(url, workdir):
    """Fetch source video. YouTube rate-limits Actions IPs (429/bot/403),
    so prefer direct sources:
      drive:<id> or drive.google.com link -> gdown (handles confirm token),
        fallback curl uc?export=download&confirm=t
      direct .mp4/.mkv/.webm/.mov URL    -> curl
      anything else                       -> yt-dlp
    """
    dest = os.path.join(workdir, "source.mp4")
    fid = drive_file_id(url)
    if fid:
        # gdown resolves Drive's virus-scan confirm interstitial for big files.
        r = subprocess.run(
            [sys.executable, "-m", "gdown", fid, "-O", dest])
        if r.returncode != 0 or not os.path.exists(dest) or os.path.getsize(dest) == 0:
            direct = ("https://drive.google.com/uc?export=download"
                      f"&confirm=t&id={fid}")
            subprocess.run(
                ["curl", "-L", "--fail", "--retry", "3", "-o", dest, direct],
                check=True)
        if not os.path.exists(dest) or os.path.getsize(dest) == 0:
            raise RuntimeError(f"Drive download produced no file (id={fid})")
        return dest
    if re.search(r"\.(mp4|mkv|webm|mov)(\?|$)", url, re.IGNORECASE):
        subprocess.run(
            ["curl", "-L", "--fail", "--retry", "3", "-o", dest, url],
            check=True)
        if not os.path.exists(dest) or os.path.getsize(dest) == 0:
            raise RuntimeError("direct URL download produced no file")
        return dest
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
        self.tracks = []  # list of dicts {id, box: np.array float, eyes: [...], miss: int}
        self.next_id = 0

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
                self.tracks.append({"id": self.next_id, "box": box,
                                    "eyes": [], "miss": 0})
                self.next_id += 1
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


# ---------------------------------------------------------------- age map
def map_target_age(apparent_age, age_min, age_max, target_age):
    """Apparent age -> child target age, preserving relative age order.

    Linear: apparent 20 -> age_min, apparent 70 -> age_max, clamped at both
    ends (apparent <=20 gives age_min, >=70 gives age_max). When
    age_min == age_max the fixed target_age override wins for every face.
    """
    if age_min == age_max:
        return float(target_age)
    t = (float(apparent_age) - 20.0) / 50.0
    t = min(1.0, max(0.0, t))
    return float(age_min + t * (age_max - age_min))


class AgeEstimator:
    """OpenCV age-net (Levi & Hassner Caffe model, Adience) apparent age.

    Files are downloaded in-runner by the workflow. Output is 8 age-bucket
    probabilities; apparent age = probability-weighted bucket midpoints.
    Any load/inference failure returns None (caller falls back to the
    age-range midpoint) so a missing model never breaks the render.
    """

    BUCKETS = [(0, 2), (4, 6), (8, 12), (15, 20),
               (25, 32), (38, 43), (48, 53), (60, 100)]
    MIDPOINTS = np.array([(a + b) / 2.0 for a, b in BUCKETS],
                         dtype=np.float64)
    MEAN = (78.4263377603, 87.7689143744, 114.895847746)

    def __init__(self, proto, model):
        self.net = None
        try:
            if os.path.isfile(proto) and os.path.isfile(model):
                self.net = cv2.dnn.readNetFromCaffe(proto, model)
                print(f"age-net loaded: {model}", flush=True)
            else:
                print(f"age-net files missing ({proto}, {model}); "
                      "using age-range midpoint", flush=True)
        except Exception as exc:
            print(f"age-net load failed: {exc}; using midpoint",
                  flush=True)
            self.net = None

    def estimate(self, face_bgr):
        """Apparent age in years for a face crop, or None on failure."""
        if self.net is None or face_bgr is None or face_bgr.size == 0:
            return None
        try:
            blob = cv2.dnn.blobFromImage(face_bgr, 1.0, (227, 227),
                                         self.MEAN, swapRB=False)
            self.net.setInput(blob)
            probs = self.net.forward().flatten().astype(np.float64)
            if probs.size != len(self.BUCKETS) or probs.sum() <= 0:
                return None
            probs = probs / probs.sum()
            return float(probs @ self.MIDPOINTS)
        except Exception:
            return None


# ---------------------------------------------------------------- SAM mode
class SamChildifier:
    """SAM age transformation (target_age years) per face, CPU, in-runner.

    Alignment: dlib 68 landmarks -> FFHQ-style quad warp to 256x256 (SAM
    input). Output face is inverse-warped into the original frame and blended
    with a feathered elliptical mask (hairline/clothes/background original).
    Keyframes: SAM runs every `keyframe_every` frames per track; in between
    the cached aligned output is re-warped with the current head quad.
    """

    def __init__(self, sam_dir, checkpoint, landmarks, target_age,
                 keyframe_every=5, age_min=5.0, age_max=13.0,
                 age_proto="pretrained_models/age_deploy.prototxt",
                 age_model="pretrained_models/age_net.caffemodel"):
        import dlib
        import torch
        sys.path.insert(0, os.path.abspath(sam_dir))
        from models.psp import pSp  # SAM repo module
        self.torch = torch
        self.target_age = float(target_age)
        self.age_min = float(age_min)
        self.age_max = float(age_max)
        # fixed override when the range collapses; else per-face mapping
        self.age_estimator = (None if self.age_min == self.age_max
                              else AgeEstimator(age_proto, age_model))
        self.age_estimates = {}  # track id -> [apparent ages], locks at 3
        self.keyframe_every = max(1, int(keyframe_every))
        self.detector = dlib.get_frontal_face_detector()
        self.predictor = dlib.shape_predictor(landmarks)
        ckpt = torch.load(checkpoint, map_location="cpu")
        opts = ckpt.get("opts") if isinstance(ckpt, dict) else None
        if opts is None:
            from argparse import Namespace
            opts = Namespace(checkpoint_path=checkpoint, device="cpu",
                             resize_outputs=True, input_nc=4,
                             stylegan_size=1024, n_styles=18,
                             encoder_type="GradualStyleEncoder",
                             start_from_latent_avg=True,
                             learn_in_w=False, output_size=256)
        else:
            if isinstance(opts, dict):
                from argparse import Namespace
                opts = Namespace(**opts)
            opts.checkpoint_path = checkpoint
            opts.device = "cpu"
            opts.resize_outputs = True
        self.net = pSp(opts)
        self.net.eval()
        for p in self.net.parameters():
            p.requires_grad = False
        self.cache = {}  # track id -> aligned output face (256x256 BGR)
        self.frame_idx = 0
        if self.age_min == self.age_max:
            age_desc = f"fixed target_age={self.target_age}"
        else:
            age_desc = (f"age range {self.age_min:g}-{self.age_max:g} "
                        "(apparent 20->min, 70->max)")
        print(f"SAM loaded: {age_desc} "
              f"keyframe_every={self.keyframe_every}", flush=True)

    def _landmarks(self, frame, box):
        import dlib
        x, y, bw, bh = [int(v) for v in box]
        rect = dlib.rectangle(max(x, 0), max(y, 0), x + bw, y + bh)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        shape = self.predictor(gray, rect)
        return np.array([[shape.part(i).x, shape.part(i).y]
                         for i in range(68)], dtype=np.float64)

    @staticmethod
    def _quad(lm):
        """FFHQ alignment quad (source coords) from 68 landmarks."""
        eye_l = lm[36:42].mean(axis=0)
        eye_r = lm[42:48].mean(axis=0)
        eye_avg = (eye_l + eye_r) / 2.0
        mouth_avg = (lm[48:54].mean(axis=0) + lm[54:60].mean(axis=0)) / 2.0
        eye_to_eye = eye_r - eye_l
        eye_to_mouth = mouth_avg - eye_avg
        x = eye_to_eye - np.flipud(eye_to_mouth) * [-1, 1]
        x /= max(np.hypot(*x), 1e-6)
        x *= max(np.hypot(*eye_to_eye) * 2.0, np.hypot(*eye_to_mouth) * 1.8)
        y = np.flipud(x) * [-1, 1]
        c = eye_avg + eye_to_mouth * 0.1
        quad = np.stack([c - x - y, c - x + y, c + x + y, c + x - y])
        return quad.astype(np.float32)

    def _target_age_for(self, tid, aligned_bgr):
        """Child target age for one track from its apparent age.

        Estimates accumulate per track and lock at 3 samples (median), so a
        character keeps one consistent child age across the scene. Missing
        age-net / failed estimate falls back to the range midpoint.
        """
        if self.age_min == self.age_max:
            return self.target_age
        samples = self.age_estimates.setdefault(tid, [])
        if len(samples) < 3 and self.age_estimator is not None:
            apparent = self.age_estimator.estimate(aligned_bgr)
            if apparent is not None:
                samples.append(apparent)
        if samples:
            apparent = float(np.median(samples))
            target = map_target_age(apparent, self.age_min, self.age_max,
                                    self.target_age)
            if len(samples) == 1:
                print(f"track {tid}: apparent ~{apparent:.0f} -> "
                      f"child age {target:.1f}", flush=True)
            return target
        return (self.age_min + self.age_max) / 2.0

    def _run_sam(self, aligned_bgr, target_age):
        torch = self.torch
        rgb = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2RGB).astype(np.float32)
        img = torch.from_numpy(rgb).permute(2, 0, 1) / 127.5 - 1.0
        age = torch.full((1, 256, 256), float(target_age) / 100.0)
        inp = torch.cat((img, age), dim=0).unsqueeze(0)
        with torch.no_grad():
            out = self.net(inp, randomize_noise=False, resize=True)
        if isinstance(out, (tuple, list)):
            out = out[0]
        arr = out[0].detach().cpu().numpy()  # 3xHxW in [-1,1]
        arr = np.clip((arr + 1.0) * 127.5, 0, 255).astype(np.uint8)
        rgb_out = np.transpose(arr, (1, 2, 0))
        bgr = cv2.cvtColor(rgb_out, cv2.COLOR_RGB2BGR)
        return cv2.resize(bgr, (256, 256), interpolation=cv2.INTER_AREA)

    def process(self, frame, tracks):
        self.frame_idx += 1
        h, w = frame.shape[:2]
        dst = np.array([[0, 0], [0, 255], [255, 255], [255, 0]],
                       dtype=np.float32)
        # feathered ellipse mask in aligned space (keeps hair edges original)
        mask_al = np.zeros((256, 256), dtype=np.float32)
        cv2.ellipse(mask_al, (128, 138), (92, 108), 0, 0, 360, 1.0, -1)
        mask_al = cv2.GaussianBlur(mask_al, (0, 0), sigmaX=14)
        out = frame.astype(np.float32)
        for tr in tracks:
            try:
                lm = self._landmarks(frame, tr["box"])
            except Exception:
                continue
            quad = self._quad(lm)
            m_fwd = cv2.getPerspectiveTransform(quad, dst)
            m_inv = cv2.getPerspectiveTransform(dst, quad)
            tid = tr["id"]
            if (tid not in self.cache
                    or self.frame_idx % self.keyframe_every == 0):
                aligned = cv2.warpPerspective(frame, m_fwd, (256, 256),
                                              flags=cv2.INTER_LINEAR,
                                              borderMode=cv2.BORDER_REPLICATE)
                try:
                    target = self._target_age_for(tid, aligned)
                    self.cache[tid] = self._run_sam(aligned, target)
                except Exception as exc:  # keep original face on failure
                    print(f"SAM failed track {tid}: {exc}", flush=True)
                    continue
            face = self.cache[tid]
            warped = cv2.warpPerspective(face, m_inv, (w, h),
                                         flags=cv2.INTER_LINEAR,
                                         borderMode=cv2.BORDER_CONSTANT)
            mask = cv2.warpPerspective(mask_al, m_inv, (w, h),
                                       flags=cv2.INTER_LINEAR,
                                       borderMode=cv2.BORDER_CONSTANT)
            m = np.clip(mask, 0, 1)[:, :, None]
            out = out * (1 - m) + warped.astype(np.float32) * m
        live = {tr["id"] for tr in tracks}
        self.cache = {k: v for k, v in self.cache.items() if k in live}
        self.age_estimates = {k: v for k, v in self.age_estimates.items()
                              if k in live}
        return np.clip(out, 0, 255).astype(np.uint8)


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
    ap.add_argument("--mode", choices=["warp", "sam"], default="warp")
    ap.add_argument("--target-age", type=float, default=8.0,
                    help="fixed SAM age, used when --age-min == --age-max")
    ap.add_argument("--age-min", type=float, default=5.0,
                    help="child age for young characters (apparent ~20)")
    ap.add_argument("--age-max", type=float, default=13.0,
                    help="child age for elders (apparent ~70)")
    ap.add_argument("--age-proto",
                    default="pretrained_models/age_deploy.prototxt")
    ap.add_argument("--age-model",
                    default="pretrained_models/age_net.caffemodel")
    ap.add_argument("--keyframe-every", type=int, default=5)
    ap.add_argument("--sam-dir", default="SAM")
    ap.add_argument("--checkpoint", default="pretrained_models/sam_ffhq_aging.pt")
    ap.add_argument("--landmarks",
                    default="pretrained_models/shape_predictor_68_face_landmarks.dat")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if not (0.0 <= args.age_min <= 100.0
            and 0.0 <= args.age_max <= 100.0):
        ap.error("--age-min/--age-max must be within 0..100")
    if args.age_min > args.age_max:
        ap.error("--age-min must be <= --age-max "
                 "(equal values keep the fixed --target-age)")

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
    sam = None
    if args.mode == "sam":
        sam = SamChildifier(args.sam_dir, args.checkpoint, args.landmarks,
                            args.target_age, args.keyframe_every,
                            age_min=args.age_min, age_max=args.age_max,
                            age_proto=args.age_proto,
                            age_model=args.age_model)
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
            frame = (sam.process(frame, tracks) if sam is not None
                     else childify_frame(frame, tracks))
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
