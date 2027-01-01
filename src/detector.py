"""Finds players and the ball in one video frame, on the computer, for free.

It uses YOLOX-S, a free, open object-detection model (Apache 2.0 license, so it
can also be used in the paid app later). The model file (about 35 MB) is
downloaded from GitHub the first time and kept in models/ (git-ignored). It runs
with onnxruntime, so no GPU and no big AI library is needed.

Game film shows players small and the ball tiny, so the frame is cut into
overlapping square tiles and each tile is checked at full detail. How big the
tiles are depends on how tall the players look in THIS film (`tune`): an
extra-wide view of the whole pitch needs many small tiles, a TV broadcast only a
few big ones. Tiles with no grass in them are skipped. Boxes found twice where
tiles overlap are merged.

Speed: about 0.07 seconds per tile on a normal laptop, so 0.5-3 s per frame.
"""
import hashlib
import time
import urllib.request
from pathlib import Path

import numpy as np

from src import config

MODEL_URL = ("https://github.com/Megvii-BaseDetection/YOLOX/releases/download/"
             "0.1.1rc0/yolox_s.onnx")
MODEL_PATH = config.ROOT / "models" / "yolox_s.onnx"
MODEL_MIN_BYTES = 30_000_000        # a smaller file means the download broke
# Fingerprint of the exact model file this app was tested with. A file that doesn't
# match was damaged in the download (or swapped), so it is thrown away and fetched again.
MODEL_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
DOWNLOAD_TRIES = 3

PERSON, BALL = 0, 32                # COCO class numbers used by the model
PERSON_MIN_SCORE = 0.3
BALL_MIN_SCORE = 0.2
OVERLAP_IOU = 0.45                  # boxes overlapping this much are the same thing
TILE_OVERLAP = 0.15                 # share of a tile shared with its neighbour
GOOD_HEIGHT = 52                    # the model finds players best when they look this tall (px)
MIN_TILE, MAX_TILE = 200, 1000      # tile side in film pixels
DEFAULT_TILE = 580


class DetectorUnavailable(RuntimeError):
    """The model can't be loaded; the message says why in plain words."""


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_model(progress=None):
    """Download the model once (checking its fingerprint). Returns its path."""
    if MODEL_PATH.exists() and MODEL_PATH.stat().st_size >= MODEL_MIN_BYTES:
        if file_sha256(MODEL_PATH) == MODEL_SHA256:
            return MODEL_PATH
        MODEL_PATH.unlink()               # damaged copy: fetch a fresh one
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    partial = MODEL_PATH.with_suffix(".part")
    last_error = None
    for attempt in range(DOWNLOAD_TRIES):
        try:
            _download(partial, progress)
            if file_sha256(partial) == MODEL_SHA256:
                partial.replace(MODEL_PATH)
                return MODEL_PATH
            last_error = "the file arrived damaged"
        except OSError as error:
            last_error = error
        partial.unlink(missing_ok=True)
        time.sleep(2 * (attempt + 1))
    raise DetectorUnavailable(
        "Couldn't download the player-finding model (35 MB) from GitHub. Check the "
        f"internet connection and try again. ({last_error})")


def _download(partial, progress):
    with urllib.request.urlopen(MODEL_URL, timeout=180) as response, open(partial, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while chunk := response.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)


class Detector:
    """Player + ball finder. Create once, then call detect(frame) per frame."""

    def __init__(self, model_path=None):
        try:
            import onnxruntime as ort
        except ImportError as error:
            raise DetectorUnavailable(
                "A part of the app is missing (onnxruntime). In the terminal, in the "
                "Sportive-Scout folder, run `pip install -r requirements.txt`, then "
                "restart the app.") from error
        path = model_path or ensure_model()
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(path), options,
                                            providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.size = self.session.get_inputs()[0].shape[2]       # 640
        self.grid, self.strides = _anchor_grid(self.size)
        self.tile = DEFAULT_TILE                                 # see tune()

    def detect(self, frame, mask=None):
        """frame: H x W x 3 RGB uint8. `mask`: optional small grass mask, to skip
        tiles with no pitch in them. Returns {"persons": [...], "balls": [...]},
        each a list of (x, y, w, h, score) in frame pixels."""
        persons, balls = [], []
        for x0, y0, tile in tiles(frame, self.tile, mask):
            p, b = self._detect_tile(tile)
            persons += [(x + x0, y + y0, w, h, s) for x, y, w, h, s in p]
            balls += [(x + x0, y + y0, w, h, s) for x, y, w, h, s in b]
        return {"persons": merge_boxes(persons), "balls": merge_boxes(balls)}

    def tune(self, frames, masks=None):
        """Learn the tile size from a few frames of this film. Tries the size that
        suits a broadcast, then smaller ones, and keeps what the players' height
        asks for. Returns their usual height in pixels, or None if nobody was found."""
        masks = masks or [None] * len(frames)
        best = None                                   # (people found, usual height)
        h, w = frames[0].shape[:2]
        sizes = {int(np.clip(v, MIN_TILE, MAX_TILE)) for v in (h * 0.6, h * 0.4, w / 10)}
        for size in sorted(sizes, reverse=True):
            self.tile = size
            tall = [p[3] for f, m in zip(frames, masks) for p in self.detect(f, m)["persons"]]
            if tall and (best is None or len(tall) > best[0]):
                best = (len(tall), float(np.median(tall)))
            if len(tall) >= 14 * len(frames):
                break                                 # plenty: no need to look closer
        if best is None:
            self.tile = DEFAULT_TILE
            return None
        self.tile = int(np.clip(self.size * best[1] / GOOD_HEIGHT, MIN_TILE, MAX_TILE))
        return best[1]

    def _detect_tile(self, tile):
        size = self.size
        h, w = tile.shape[:2]
        scale = min(size / h, size / w)
        padded = np.full((size, size, 3), 114, np.uint8)
        padded[:int(h * scale), :int(w * scale)] = _resize(tile, int(w * scale), int(h * scale))
        x = padded[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32)   # model wants BGR
        out = self.session.run(None, {self.input_name: x})[0][0]
        centers = (out[:, :2] + self.grid) * self.strides
        sizes = np.exp(out[:, 2:4]) * self.strides
        boxes = np.concatenate([centers - sizes / 2, sizes], axis=1) / scale
        found = []
        for cls, min_score in ((PERSON, PERSON_MIN_SCORE), (BALL, BALL_MIN_SCORE)):
            scores = out[:, 4] * out[:, 5 + cls]
            keep = scores >= min_score
            found.append(merge_boxes([(*b, float(s)) for b, s in zip(boxes[keep], scores[keep])]))
        return found


def _anchor_grid(size):
    """Where each of the model's outputs sits (YOLOX decodes boxes relative to it)."""
    grids, strides = [], []
    for stride in (8, 16, 32):
        n = size // stride
        ys, xs = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        grids.append(np.stack((xs, ys), 2).reshape(-1, 2))
        strides.append(np.full((n * n, 1), stride))
    return np.concatenate(grids).astype(np.float32), np.concatenate(strides).astype(np.float32)


def _starts(length, tile):
    """Where tiles start along one side so they cover it, overlapping a little."""
    if length <= tile:
        return [0]
    n = int(np.ceil((length - tile) / (tile * (1 - TILE_OVERLAP)))) + 1
    return [int(round(v)) for v in np.linspace(0, length - tile, n)]


def tiles(frame, size, mask=None):
    """Overlapping square pieces of the part of the frame with grass: [(x0, y0, piece)].
    Starts one player's height above the grass, so heads are not cut off."""
    h, w = frame.shape[:2]
    top = bottom = None
    if mask is not None and mask.any():
        rows = np.flatnonzero(mask.mean(axis=1) > 0.05)
        if rows.size:
            to_px = h / mask.shape[0]
            top = max(0, int(rows[0] * to_px - 0.12 * size))
            bottom = min(h, int((rows[-1] + 1) * to_px))
    top, bottom = (0, h) if top is None else (top, bottom)
    out = []
    for dy in _starts(bottom - top, size):
        for x0 in _starts(w, size):
            y0 = top + dy
            if mask is not None and mask.any():
                sy, sx = mask.shape[0] / h, mask.shape[1] / w
                piece = mask[int(y0 * sy):int((y0 + size) * sy) + 1,
                             int(x0 * sx):int((x0 + size) * sx) + 1]
                if piece.mean() < 0.03:
                    continue                          # sky, trees, stands
            out.append((x0, y0, frame[y0:min(bottom, y0 + size), x0:x0 + size]))
    return out


def _resize(img, w, h):
    """Shrink with area averaging, enlarge smoothly. (Area averaging when enlarging
    gives blocky pictures in which the model finds nobody.)"""
    import cv2
    grow = h > img.shape[0]
    return cv2.resize(img, (w, h), interpolation=cv2.INTER_LINEAR if grow else cv2.INTER_AREA)


def iou(a, b):
    """Overlap of two (x, y, w, h, ...) boxes: 0 = apart, 1 = the same box."""
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw = max(0.0, min(ax2, bx2) - max(a[0], b[0]))
    ih = max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def merge_boxes(boxes, limit=OVERLAP_IOU):
    """Keep the best box of each overlapping group (also merges a player cut in
    two by a tile edge: a box mostly inside a bigger one is dropped)."""
    kept = []
    for box in sorted(boxes, key=lambda b: -b[4]):
        if all(iou(box, k) < limit and _inside_share(box, k) < 0.7 for k in kept):
            kept.append(tuple(float(v) for v in box))
    return kept


def _inside_share(a, b):
    """Share of box a that lies inside box b."""
    iw = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    ih = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    area = a[2] * a[3]
    return iw * ih / area if area > 0 else 0.0
