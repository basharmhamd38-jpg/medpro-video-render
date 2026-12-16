#!/usr/bin/env python3
"""Childify one shard of a video: same people, clothes and scene, child-like faces.

Runs ONLY on GitHub Actions (owner forbids local rendering).
Per frame, for each detected face:
  * head/face region gently magnified (child head proportion)
  * eyes enlarged (local warp around detected eyes)
  * cheeks rounded / jaw softened (lower-face warp + smoothing)
  * skin smoothed inside the face ellipse, rosy cheeks added
Clothes, background and audio are untouched. Detection is MediaPipe
FaceDetection (short-range + full-range models, low 0.30 confidence,
on an upscaled frame) augmented by dlib HOG with upsampling and a
low-threshold Haar fallback, merged by NMS and tracked across frames --
Haar alone missed the small/profile faces in episode scenes. Per-shard
summary logs faces detected vs faces actually transformed; SAM mode
FAILS the shard if 0 faces were transformed (no silent pass-through of
the original faces). Optional cartoonize pass after childify.

Modes:
  warp  fast OpenCV warp (default)
  cradle strongest: Cradle2Cane (NeurIPS 2025, SDXL-Turbo two-pass,
        CC BY-NC) age transformation per face on CPU float32, 512px
        aligned crop, prompt "a face image of a {age} years old
        {gender}", identity pass via ArcFace+CLIP projections. Very
        slow on CPU (minutes per face keyframe): use keyframe_every>=10
        and --max-engine-runs for a first single-face test.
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
def _iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x0, y0 = max(ax, bx), max(ay, by)
    x1, y1 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    return inter / max(aw * ah + bw * bh - inter, 1e-6)


def _nms(detections, iou_thresh=0.35):
    """Merge duplicate boxes from different detectors, best score first."""
    kept = []
    for det in sorted(detections, key=lambda d: -d["score"]):
        if all(_iou(det["box"], k["box"]) < iou_thresh for k in kept):
            kept.append(det)
    return kept


class FaceTracker:
    """MediaPipe (short+full range) + dlib HOG upsample + Haar detection.

    Haar alone missed small/profile faces in wide episode shots and the
    old code downscaled frames to 640px wide before detecting, shrinking
    faces further. Now: MediaPipe FaceDetection model_selection 0 (short
    range) and 1 (full range) at low 0.30 confidence on a frame upscaled
    toward 1920px wide, augmented by dlib HOG with 1x upsampling (every
    3rd frame, or every frame if MediaPipe is unavailable) and a
    low-threshold Haar pass when nothing else fired. Boxes are merged by
    NMS, matched to tracks by nearest centre and EMA-smoothed; a track
    survives up to 10 missed frames for re-identification but is only
    returned for transforming while miss <= 3.
    """

    def __init__(self):
        self.tracks = []  # {id, box, raw_box, eyes, miss, source}
        self.next_id = 0
        self.frame_idx = 0
        self.stats = {"frames": 0, "frames_with_detection": 0,
                      "faces_detected": 0, "tracks_created": 0,
                      "by_source": {}}
        # MediaPipe primary detector (installed by the workflow)
        self.mp_detectors = []
        try:
            import mediapipe as mp
            for model_selection in (0, 1):  # short range, full range
                self.mp_detectors.append(
                    mp.solutions.face_detection.FaceDetection(
                        model_selection=model_selection,
                        min_detection_confidence=0.30))
            print("face detection: MediaPipe short+full range @0.30",
                  flush=True)
        except Exception as exc:
            print(f"WARNING MediaPipe unavailable ({exc}); "
                  "falling back to dlib HOG + Haar", flush=True)
        # dlib HOG augment (dlib-bin in workflow; also needed for SAM)
        self.dlib_detector = None
        try:
            import dlib
            self.dlib_detector = dlib.get_frontal_face_detector()
        except Exception as exc:
            print(f"WARNING dlib unavailable ({exc})", flush=True)
        # Haar last-resort fallback (low thresholds, upscaled frame)
        self.face_cascade = None
        self.eye_cascade = None
        try:
            base = cv2.data.haarcascades
            self.face_cascade = cv2.CascadeClassifier(
                base + "haarcascade_frontalface_default.xml")
            self.eye_cascade = cv2.CascadeClassifier(
                base + "haarcascade_eye.xml")
            self.profile_cascade = cv2.CascadeClassifier(
                base + "haarcascade_profileface.xml")
        except Exception as exc:
            print(f"WARNING Haar unavailable ({exc})", flush=True)
            self.profile_cascade = None
        if not self.mp_detectors and self.dlib_detector is None \
                and self.face_cascade is None:
            raise RuntimeError("no face detector available "
                               "(mediapipe/dlib/opencv all failed)")

    # -- individual detectors: each returns [{box, eyes, score, source}]
    def _detect_mediapipe(self, frame):
        h, w = frame.shape[:2]
        factor = min(2.0, 1920.0 / max(w, 1)) if w < 1920 else 1.0
        if factor > 1.0:
            big = cv2.resize(frame, (int(w * factor), int(h * factor)),
                             interpolation=cv2.INTER_LINEAR)
        else:
            big = frame
        rgb = cv2.cvtColor(big, cv2.COLOR_BGR2RGB)
        rgb.flags.writeable = False
        out = []
        for det in self.mp_detectors:
            try:
                results = det.process(rgb)
            except Exception as exc:
                print(f"MediaPipe process failed: {exc}", flush=True)
                continue
            for d in (results.detections or []):
                bb = d.location_data.relative_bounding_box
                box = np.array([bb.xmin * w, bb.ymin * h,
                                bb.width * w, bb.height * h],
                               dtype=np.float64)
                if box[2] < 12 or box[3] < 12:
                    continue
                eyes = []
                kps = d.location_data.relative_keypoints
                if len(kps) >= 2:  # right eye, left eye, nose, mouth, ears
                    for kp in kps[:2]:
                        eyes.append((kp.x * w, kp.y * h,
                                     max(box[2], box[3]) * 0.11))
                score = float(d.score[0]) if d.score else 0.5
                out.append({"box": box, "eyes": eyes, "score": score,
                            "source": "mediapipe"})
        return out

    def _detect_dlib(self, frame):
        if self.dlib_detector is None:
            return []
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        out = []
        try:
            # 1x upsampling catches faces half the usual HOG minimum size
            rects, scores, _ = self.dlib_detector.run(gray, 1, -0.5)
        except Exception:
            rects, scores = self.dlib_detector(gray, 1), None
        for i, r in enumerate(rects):
            box = np.array([r.left(), r.top(), r.width(), r.height()],
                           dtype=np.float64)
            if box[2] < 12 or box[3] < 12:
                continue
            score = 0.45
            if scores is not None and i < len(scores):
                score = 0.45 + min(0.4, max(0.0, float(scores[i])) * 0.2)
            out.append({"box": box, "eyes": [], "score": score,
                        "source": "dlib"})
        return out

    def _detect_haar(self, frame):
        if self.face_cascade is None:
            return []
        h, w = frame.shape[:2]
        factor = min(2.0, 1920.0 / max(w, 1)) if w < 1920 else 1.0
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        if factor > 1.0:
            gray = cv2.resize(gray, (int(w * factor), int(h * factor)),
                              interpolation=cv2.INTER_LINEAR)
        min_size = max(20, int(min(h, w) * 0.035 * factor))
        out = []
        cascades = [self.face_cascade]
        if self.profile_cascade is not None:
            cascades.append(self.profile_cascade)
        for cascade in cascades:
            for flip in (False, True):
                img = cv2.flip(gray, 1) if flip else gray
                boxes = cascade.detectMultiScale(
                    img, scaleFactor=1.08, minNeighbors=3,
                    minSize=(min_size, min_size))
                for (x, y, bw, bh) in boxes:
                    if flip:
                        x = gray.shape[1] - x - bw
                    box = np.array([x / factor, y / factor,
                                    bw / factor, bh / factor],
                                   dtype=np.float64)
                    out.append({"box": box, "eyes": [], "score": 0.35,
                                "source": "haar"})
                if not flip and cascade is self.face_cascade:
                    break  # frontal cascade: one pass is enough
        return out

    def _detect(self, frame):
        detections = []
        if self.mp_detectors:
            detections += self._detect_mediapipe(frame)
        # dlib augments MediaPipe (profile/small misses); every frame when
        # MediaPipe is missing or found nothing, else every 3rd frame.
        if self.dlib_detector is not None and (
                not detections or self.frame_idx % 3 == 0):
            detections += self._detect_dlib(frame)
        if not detections:
            detections += self._detect_haar(frame)
        return _nms(detections)

    @staticmethod
    def _expand(box, frame_shape):
        """Tight detector box -> head box (forehead/chin included)."""
        h, w = frame_shape[:2]
        x, y, bw, bh = box
        x0 = max(0.0, x - bw * 0.16)
        y0 = max(0.0, y - bh * 0.28)
        x1 = min(float(w), x + bw * 1.16)
        y1 = min(float(h), y + bh * 1.14)
        return np.array([x0, y0, max(x1 - x0, 1.0), max(y1 - y0, 1.0)],
                        dtype=np.float64)

    def _eyes_for(self, frame, tr):
        if tr["eyes"]:
            return tr["eyes"]
        x, y, bw, bh = [int(v) for v in tr["box"]]
        x, y = max(x, 0), max(y, 0)
        if self.eye_cascade is not None:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            roi = gray[y:y + int(bh * 0.62), x:x + bw]
            if roi.size:
                found = self.eye_cascade.detectMultiScale(
                    roi, scaleFactor=1.12, minNeighbors=4,
                    minSize=(max(8, bw // 10), max(8, bw // 10)))
                eyes = [(x + ex + ew / 2.0, y + ey + eh / 2.0,
                         max(ew, eh) * 0.62)
                        for (ex, ey, ew, eh)
                        in sorted(found, key=lambda e: e[0])[:2]]
                if eyes:
                    return eyes
        # anatomical fallback: eyes at 38% height, 32%/68% width
        return [(x + bw * 0.32, y + bh * 0.38, bw * 0.11),
                (x + bw * 0.68, y + bh * 0.38, bw * 0.11)]

    def update(self, frame):
        self.frame_idx += 1
        self.stats["frames"] += 1
        detections = self._detect(frame)
        if detections:
            self.stats["frames_with_detection"] += 1
            self.stats["faces_detected"] += len(detections)
            for d in detections:
                src = self.stats["by_source"]
                src[d["source"]] = src.get(d["source"], 0) + 1
        used = set()
        for det in detections:
            raw = det["box"]
            box = self._expand(raw, frame.shape)
            centre = box[:2] + box[2:] / 2
            best, best_d = None, 1e18
            for i, tr in enumerate(self.tracks):
                if i in used:
                    continue
                tc = tr["box"][:2] + tr["box"][2:] / 2
                d = float(np.linalg.norm(centre - tc))
                if d < best_d:
                    best, best_d = i, d
            if best is not None and best_d < max(box[2], box[3]) * 1.2:
                tr = self.tracks[best]
                tr["box"] = 0.55 * tr["box"] + 0.45 * box
                tr["raw_box"] = 0.55 * tr["raw_box"] + 0.45 * raw
                if det["eyes"]:
                    tr["eyes"] = det["eyes"]
                tr["miss"] = 0
                tr["source"] = det["source"]
                used.add(best)
            else:
                self.tracks.append({"id": self.next_id, "box": box,
                                    "raw_box": raw, "eyes": det["eyes"],
                                    "miss": 0, "source": det["source"]})
                self.next_id += 1
                self.stats["tracks_created"] += 1
                used.add(len(self.tracks) - 1)
        for i, tr in enumerate(self.tracks):
            if i not in used:
                tr["miss"] += 1
        self.tracks = [t for t in self.tracks if t["miss"] <= 10]
        live = [t for t in self.tracks if t["miss"] <= 3]
        for tr in live:
            if not tr["eyes"]:
                tr["eyes"] = self._eyes_for(frame, tr)
        return live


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


class GenderEstimator:
    """OpenCV gender-net (Levi & Hassner) -> 'male'/'female' for prompts.

    Cradle2Cane was trained with gender in the age prompt, so a wrong
    or missing gender weakens the transform. Missing model -> 'male'
    fallback is logged by caller stats, never silent in summary.
    """

    MEAN = (78.4263377603, 87.7689143744, 114.895847746)

    def __init__(self, proto, model):
        self.net = None
        try:
            if os.path.isfile(proto) and os.path.isfile(model):
                self.net = cv2.dnn.readNetFromCaffe(proto, model)
                print(f"gender-net loaded: {model}", flush=True)
            else:
                print(f"gender-net files missing ({proto}, {model}); "
                      "prompt gender falls back to 'male'", flush=True)
        except Exception as exc:
            print(f"gender-net load failed: {exc}", flush=True)

    def estimate(self, face_bgr):
        if self.net is None or face_bgr is None or face_bgr.size == 0:
            return None
        try:
            blob = cv2.dnn.blobFromImage(face_bgr, 1.0, (227, 227),
                                         self.MEAN, swapRB=False)
            self.net.setInput(blob)
            probs = self.net.forward().flatten()
            if probs.size != 2:
                return None
            return "male" if probs[0] >= probs[1] else "female"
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
        self.apparent_age = {}   # track id -> apparent age (for prompts)
        self.max_engine_runs = 0  # 0 = unlimited (test cap for cradle)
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
        # Loud weight-load verification: pSp loads the encoder with
        # strict=False, so a key-prefix mismatch (e.g. 'module.encoder.')
        # would silently leave the encoder RANDOM and produce saturated
        # color blobs. Compare checkpoint keys against the built model.
        state = ckpt.get("state_dict", ckpt) if isinstance(ckpt, dict) else {}
        ckpt_keys = [k for k in state if isinstance(k, str)]
        prefixes = {}
        for k in ckpt_keys:
            prefixes[k.split(".")[0]] = prefixes.get(k.split(".")[0], 0) + 1
        print(f"SAM checkpoint: {len(ckpt_keys)} tensors, top-level "
              f"prefixes={prefixes}, latent_avg={'latent_avg' in ckpt}, "
              f"opts output_size={getattr(opts, 'output_size', None)} "
              f"input_nc={getattr(opts, 'input_nc', None)} "
              f"start_from_latent_avg="
              f"{getattr(opts, 'start_from_latent_avg', None)} "
              f"start_from_encoded_w_plus="
              f"{getattr(opts, 'start_from_encoded_w_plus', None)}",
              flush=True)
        self.net = pSp(opts)
        model_keys = set(self.net.state_dict().keys())
        loaded = model_keys.intersection(ckpt_keys)
        missing = sorted(model_keys - set(ckpt_keys))
        unexpected = sorted(set(ckpt_keys) - model_keys)
        coverage = len(loaded) / max(len(model_keys), 1)
        print(f"SAM weight coverage: {len(loaded)}/{len(model_keys)} "
              f"model tensors ({coverage:.1%}); missing={len(missing)} "
              f"e.g. {missing[:5]}; unexpected={len(unexpected)} "
              f"e.g. {unexpected[:5]}", flush=True)
        if coverage < 0.90:
            raise RuntimeError(
                f"SAM weights did NOT load: coverage {coverage:.1%} "
                f"({len(loaded)}/{len(model_keys)}), prefixes={prefixes}, "
                f"missing e.g. {missing[:5]} -- refusing to render "
                "with random weights")
        self.net.eval()
        for p in self.net.parameters():
            p.requires_grad = False
        self.cache = {}  # track id -> aligned output face (256x256 BGR)
        self.frame_idx = 0
        self.stats = {"faces_attempted": 0, "faces_transformed": 0,
                      "sam_runs": 0, "sam_failures": 0,
                      "landmark_failures": 0, "cache_rewarps": 0}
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
            self.apparent_age[tid] = apparent
            target = map_target_age(apparent, self.age_min, self.age_max,
                                    self.target_age)
            if len(samples) == 1:
                print(f"track {tid}: apparent ~{apparent:.0f} -> "
                      f"child age {target:.1f}", flush=True)
            return target
        return (self.age_min + self.age_max) / 2.0

    def _run_engine(self, aligned_bgr, target_age, tid):
        return self._run_sam(aligned_bgr, target_age)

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
        # Output sanity gate: a healthy SAM face sits mostly inside
        # [-1,1] with moderate std; saturated color blobs (broken
        # weights/ops) pin most pixels at the extremes. Fail loudly
        # instead of blending garbage over the face.
        frac_extreme = float(np.mean(np.abs(arr) > 1.5))
        std = float(arr.std())
        if not np.isfinite(arr).all() or frac_extreme > 0.25 or std > 1.5:
            raise RuntimeError(
                f"SAM output looks like noise: std={std:.2f} "
                f"frac|v|>1.5={frac_extreme:.2%} "
                f"range=[{arr.min():.2f},{arr.max():.2f}]")
        if not getattr(self, "_sanity_logged", False):
            self._sanity_logged = True
            print(f"SAM first output OK: std={std:.3f} "
                  f"frac|v|>1.5={frac_extreme:.2%} "
                  f"range=[{arr.min():.2f},{arr.max():.2f}]", flush=True)
        arr = np.clip((arr + 1.0) * 127.5, 0, 255).astype(np.uint8)
        rgb_out = np.transpose(arr, (1, 2, 0))
        bgr = cv2.cvtColor(rgb_out, cv2.COLOR_RGB2BGR)
        face = cv2.resize(bgr, (256, 256), interpolation=cv2.INTER_AREA)
        return self._childify_post(face)

    @staticmethod
    def _childify_post(face):
        """Child proportions + skin smoothing on aligned 256 face.

        SAM alone makes a younger adult; children differ in proportions:
        bigger eyes, fuller cheeks, smaller jaw/chin, smoother skin.
        Applied as a smooth remap in aligned space so it is consistent
        per cached keyframe.
        """
        h, w = face.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx = w / 2.0
        # smaller jaw/chin: squeeze lower face horizontally toward centre,
        # ramping from y=150 (cheekbones) to chin
        t = np.clip((yy - 150.0) / 90.0, 0, 1)
        squeeze = 1.0 - 0.13 * t * t
        src_x = cx + (xx - cx) / squeeze
        src_y = yy.copy()
        # fuller cheeks: bulge outward around y=140-185
        cheek = np.exp(-((yy - 162.0) / 34.0) ** 2)
        src_x = cx + (src_x - cx) * (1.0 - 0.05 * cheek)
        # bigger eyes: local magnification around aligned eye centres
        for ex, ey in ((92.0, 112.0), (164.0, 112.0)):
            dx, dy = xx - ex, yy - ey
            r2 = dx * dx + dy * dy
            fall = np.exp(-r2 / (2 * 30.0 ** 2))
            src_x -= dx * 0.14 * fall
            src_y -= dy * 0.14 * fall
        warped = cv2.remap(face, src_x, src_y, cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REPLICATE)
        # smooth child skin, keep edges: bilateral + gentle blend
        smooth = cv2.bilateralFilter(warped, 9, 55, 55)
        out = cv2.addWeighted(warped, 0.45, smooth, 0.55, 0)
        # slight freshness: brightness/saturation lift
        hsv = cv2.cvtColor(out, cv2.COLOR_BGR2HSV).astype(np.float32)
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.08, 0, 255)
        hsv[:, :, 2] = np.clip(hsv[:, :, 2] * 1.04 + 3, 0, 255)
        return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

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
            self.stats["faces_attempted"] += 1
            try:
                # tight detector box suits the landmark predictor better
                # than the expanded head box
                lm = self._landmarks(frame, tr.get("raw_box", tr["box"]))
            except Exception:
                self.stats["landmark_failures"] += 1
                continue
            quad = self._quad(lm)
            m_fwd = cv2.getPerspectiveTransform(quad, dst)
            m_inv = cv2.getPerspectiveTransform(dst, quad)
            tid = tr["id"]
            capped = (self.max_engine_runs
                      and self.stats["sam_runs"] >= self.max_engine_runs)
            if not capped and (tid not in self.cache
                    or self.frame_idx % self.keyframe_every == 0):
                aligned = cv2.warpPerspective(frame, m_fwd, (256, 256),
                                              flags=cv2.INTER_LINEAR,
                                              borderMode=cv2.BORDER_REPLICATE)
                try:
                    target = self._target_age_for(tid, aligned)
                    self.stats["sam_runs"] += 1
                    self.cache[tid] = self._run_engine(aligned, target, tid)
                except Exception as exc:
                    self.stats["sam_failures"] += 1
                    print(f"engine failed track {tid}: {exc}", flush=True)
                    if tid not in self.cache:
                        continue  # no transformed face to blend
            else:
                self.stats["cache_rewarps"] += 1
            if tid not in self.cache:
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
            self.stats["faces_transformed"] += 1
        live = {tr["id"] for tr in tracks}
        self.cache = {k: v for k, v in self.cache.items() if k in live}
        self.age_estimates = {k: v for k, v in self.age_estimates.items()
                              if k in live}
        self.apparent_age = {k: v for k, v in self.apparent_age.items()
                             if k in live}
        return np.clip(out, 0, 255).astype(np.uint8)


# ------------------------------------------------------------- Cradle mode
class CradleChildifier(SamChildifier):
    """Cradle2Cane two-pass SDXL-Turbo age transform, CPU float32.

    Reuses SAM mode's detection/tracking/alignment/blend/cache machinery;
    only the per-keyframe face transform differs. Aligned 256 crop is
    upscaled to the model's 512 training resolution; output is resized
    back to 256 for the feathered blend, so clothes/scene stay original.
    Prompt/labels come from the track's apparent age (age-net), mapped
    child target age (5-13 range) and gender-net estimate, locked per
    track. Fixed generator seed per track for temporal consistency.
    """

    def __init__(self, cradle_dir, models_dir, landmarks, target_age,
                 keyframe_every=10, age_min=5.0, age_max=13.0,
                 age_proto="pretrained_models/age_deploy.prototxt",
                 age_model="pretrained_models/age_net.caffemodel",
                 gender_proto="pretrained_models/gender_deploy.prototxt",
                 gender_model="pretrained_models/gender_net.caffemodel",
                 max_engine_runs=0):
        import dlib
        import time
        import torch
        import yaml
        from types import SimpleNamespace
        self.torch = torch
        self._time = time
        torch.set_num_threads(os.cpu_count() or 4)
        self.target_age = float(target_age)
        self.age_min = float(age_min)
        self.age_max = float(age_max)
        self.age_estimator = AgeEstimator(age_proto, age_model)
        self.gender_estimator = GenderEstimator(gender_proto, gender_model)
        self.age_estimates = {}
        self.apparent_age = {}
        self.gender_by_track = {}
        self.max_engine_runs = int(max_engine_runs)
        self.keyframe_every = max(1, int(keyframe_every))
        self.detector = dlib.get_frontal_face_detector()
        self.predictor = dlib.shape_predictor(landmarks)
        self.cache = {}
        self.frame_idx = 0
        self.stats = {"faces_attempted": 0, "faces_transformed": 0,
                      "sam_runs": 0, "sam_failures": 0,
                      "landmark_failures": 0, "cache_rewarps": 0,
                      "engine_seconds": 0.0, "gender_fallbacks": 0}
        sys.path.insert(0, os.path.abspath(cradle_dir))
        # Circular import in Cradle2Cane: infer.py imports
        # lib.utils.train_utils at top, and train_utils does
        # `from infer import infer_image_with_ID, load_models_for_infer`.
        # Importing infer first leaves it partially initialized (its
        # functions not yet defined) when train_utils asks for them.
        # Importing train_utils FIRST works, exactly as running infer.py
        # as a script does: train_utils triggers a full load of infer,
        # whose `from lib.utils import train_utils` only needs the
        # (partial) module object, so infer finishes defining its
        # functions and train_utils then imports them successfully.
        import lib.utils.train_utils  # noqa: F401  (breaks the cycle)
        from infer import load_models_for_infer, single_infer
        self._single_infer = single_infer
        hparams = os.path.join(models_dir, "Cradle2Cane", "hparams.yml")
        with open(hparams) as f:
            config = SimpleNamespace(**yaml.safe_load(f))
        # hparams paths are relative to the training repo layout; point
        # them at the runner layout downloaded by the workflow.
        config.pretrained_model_name_or_path = os.path.join(
            models_dir, "sdxl-turbo")
        config.pretrained_vae_model_name_or_path = os.path.join(
            models_dir, "sdxl-vae-fp16-fix")
        config.output_dir = os.path.join(models_dir, "Cradle2Cane")
        config.arcface_weight = os.path.join(models_dir, "backbone.pth")
        config.clip_L_path = os.path.join(
            models_dir, "clip-vit-large-patch14")
        config.variant = "fp16"  # fp16 files, cast to float32 on CPU
        config.revision = None
        config.one_threshold = True   # in-the-wild strength (README)
        config.addition_prompt = None
        config.prompt_mode = "normal"
        for path in (config.pretrained_model_name_or_path,
                     config.pretrained_vae_model_name_or_path,
                     config.output_dir, config.arcface_weight,
                     config.clip_L_path):
            if not os.path.exists(path):
                raise RuntimeError(f"Cradle2Cane model path missing: {path}")
        print("loading Cradle2Cane (SDXL-Turbo fp32 CPU)...", flush=True)
        t0 = time.time()
        self.config = config
        self.models = load_models_for_infer(config, "cpu", torch.float16)
        self.models["pipeline"].set_progress_bar_config(disable=True)
        print(f"Cradle2Cane loaded in {time.time()-t0:.0f}s; "
              f"age range {self.age_min:g}-{self.age_max:g}, "
              f"keyframe_every={self.keyframe_every}, "
              f"max_engine_runs={self.max_engine_runs or 'unlimited'}",
              flush=True)

    def _run_engine(self, aligned_bgr, target_age, tid):
        from PIL import Image
        torch = self.torch
        apparent = self.apparent_age.get(tid)
        if apparent is None:
            apparent = self.age_estimator.estimate(aligned_bgr) or 35.0
            self.apparent_age[tid] = apparent
        gender = self.gender_by_track.get(tid)
        if gender is None:
            gender = self.gender_estimator.estimate(aligned_bgr)
            if gender is None:
                gender = "male"
                self.stats["gender_fallbacks"] += 1
            self.gender_by_track[tid] = gender
            print(f"track {tid}: apparent ~{apparent:.0f} {gender} -> "
                  f"child age {target_age:.1f}", flush=True)
        rgb = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb).resize((512, 512), Image.LANCZOS)
        generator = torch.Generator(device="cpu").manual_seed(1000 + tid)
        labels = {"age": int(round(apparent)), "gender": gender}
        t0 = self._time.time()
        with torch.no_grad():
            result = self._single_infer(
                config=self.config, models=self.models,
                weight_dtype=torch.float16, labels=labels,
                input_image=pil, target_ages=int(round(target_age)),
                generator=generator, save_combine=False)
        secs = self._time.time() - t0
        self.stats["engine_seconds"] += secs
        print(f"cradle run track {tid}: {secs:.0f}s "
              f"(total engine {self.stats['engine_seconds']:.0f}s)",
              flush=True)
        out = np.asarray(result.convert("RGB"))
        if out.size == 0 or not np.isfinite(out).all():
            raise RuntimeError("Cradle2Cane output empty/non-finite")
        bgr = cv2.cvtColor(out, cv2.COLOR_RGB2BGR)
        face = cv2.resize(bgr, (256, 256), interpolation=cv2.INTER_AREA)
        return self._childify_post(face)

    @staticmethod
    def _childify_post(face):
        """Child proportions + skin smoothing on aligned 256 face.

        SAM alone makes a younger adult; children differ in proportions:
        bigger eyes, fuller cheeks, smaller jaw/chin, smoother skin.
        Applied as a smooth remap in aligned space so it is consistent
        per cached keyframe.
        """
        h, w = face.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx = w / 2.0
        # smaller jaw/chin: squeeze lower face horizontally toward centre,
        # ramping from y=150 (cheekbones) to chin
        t = np.clip((yy - 150.0) / 90.0, 0, 1)
        squeeze = 1.0 - 0.13 * t * t
        src_x = cx + (xx - cx) / squeeze
        src_y = yy.copy()
        # fuller cheeks: bulge outward around y=140-185
        cheek = np.exp(-((yy - 162.0) / 34.0) ** 2)
        src_x = cx + (src_x - cx) * (1.0 - 0.05 * cheek)
        # bigger eyes: local magnification around aligned eye centres
        for ex, ey in ((92.0, 112.0), (164.0, 112.0)):
            dx, dy = xx - ex, yy - ey
            r2 = dx * dx + dy * dy
            fall = np.exp(-r2 / (2 * 30.0 ** 2))
            src_x -= dx * 0.14 * fall
            src_y -= dy * 0.14 * fall
        warped = cv2.remap(face, src_x, src_y, cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REPLICATE)
        # smooth child skin, keep edges: bilateral + gentle blend
        smooth = cv2.bilateralFilter(warped, 9, 55, 55)
        out = cv2.addWeighted(warped, 0.45, smooth, 0.55, 0)
        # slight freshness: brightness/saturation lift
        hsv = cv2.cvtColor(out, cv2.COLOR_BGR2HSV).astype(np.float32)
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.08, 0, 255)
        hsv[:, :, 2] = np.clip(hsv[:, :, 2] * 1.04 + 3, 0, 255)
        return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)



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
    ap.add_argument("--mode", choices=["warp", "sam", "cradle"],
                    default="warp")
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
    ap.add_argument("--cradle-dir", default="Cradle2Cane")
    ap.add_argument("--cradle-models", default="models")
    ap.add_argument("--gender-proto",
                    default="pretrained_models/gender_deploy.prototxt")
    ap.add_argument("--gender-model",
                    default="pretrained_models/gender_net.caffemodel")
    ap.add_argument("--max-engine-runs", type=int, default=0,
                    help="cap model runs per shard (0=unlimited); "
                         "cradle single-face test")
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
    # source lives outside the artifact dir so out/*.mp4 is output-only
    src_dir = os.path.join(workdir, "_src")
    os.makedirs(src_dir, exist_ok=True)
    src = download(args.url, src_dir)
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
    elif args.mode == "cradle":
        sam = CradleChildifier(
            args.cradle_dir, args.cradle_models, args.landmarks,
            args.target_age, args.keyframe_every,
            age_min=args.age_min, age_max=args.age_max,
            age_proto=args.age_proto, age_model=args.age_model,
            gender_proto=args.gender_proto,
            gender_model=args.gender_model,
            max_engine_runs=args.max_engine_runs)
    frame_bytes = width * height * 3
    count = faces_seen = warp_transformed = 0
    while True:
        raw = decode.stdout.read(frame_bytes)
        if len(raw) < frame_bytes:
            break
        frame = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3).copy()
        tracks = tracker.update(frame)
        if tracks:
            faces_seen += 1
            if sam is not None:
                frame = sam.process(frame, tracks)
            else:
                frame = childify_frame(frame, tracks)
                warp_transformed += len(tracks)
        if args.cartoonize:
            frame = cartoonize(frame)
        encode.stdin.write(frame.tobytes())
        count += 1
        if count % 100 == 0:
            print(f"  {count} frames, faces in {faces_seen}, "
                  f"detected={tracker.stats['faces_detected']}", flush=True)
    decode.wait()
    encode.stdin.close()
    encode.wait()
    if encode.returncode != 0 or count == 0:
        raise SystemExit(f"encode failed rc={encode.returncode} frames={count}")
    transformed = (sam.stats["faces_transformed"] if sam is not None
                   else warp_transformed)
    summary = {
        "shard": args.shard, "shards": args.shards, "mode": args.mode,
        "frames": count, "frames_with_faces": faces_seen,
        "faces_detected": tracker.stats["faces_detected"],
        "frames_with_detection": tracker.stats["frames_with_detection"],
        "unique_tracks": tracker.stats["tracks_created"],
        "detections_by_source": tracker.stats["by_source"],
        "faces_transformed": transformed,
    }
    if sam is not None:
        summary.update({k: sam.stats[k] for k in
                        ("faces_attempted", "sam_runs", "sam_failures",
                         "landmark_failures", "cache_rewarps")})
        summary["engine_runs"] = sam.stats["sam_runs"]
        for k in ("engine_seconds", "gender_fallbacks"):
            if k in sam.stats:
                summary[k] = sam.stats[k]
    print("CHILDIFY_SUMMARY " + json.dumps(summary), flush=True)
    if args.mode in ("sam", "cradle") and transformed == 0:
        # Never ship an unchanged video as a successful childify shard.
        try:
            os.remove(args.out)
        except OSError:
            pass
        raise SystemExit(
            f"shard {args.shard} FAILED: {args.mode} transformed 0 faces "
            f"(detected={summary['faces_detected']} "
            f"tracks={summary['unique_tracks']} "
            f"sam_failures={summary.get('sam_failures')} "
            f"landmark_failures={summary.get('landmark_failures')}); "
            "refusing silent pass-through of original faces")
    if transformed == 0:
        print("WARNING: 0 faces transformed in this shard", flush=True)
    print(f"done: {count} frames, faces_detected="
          f"{summary['faces_detected']}, faces_transformed={transformed} "
          f"-> {args.out}", flush=True)


if __name__ == "__main__":
    main()
