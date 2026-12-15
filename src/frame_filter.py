"""Frame filter: drop frames that are not worth Claude's time before grids are built.

This runs on your computer with simple pixel math (no AI, no usage limits), so
every frame it drops is one less image Claude has to look at.

Two rules:
  1. Skip close-ups and replays. A wide "tactical" camera shot is mostly grass,
     so we measure how much of the frame is pitch-green. Close-ups of players,
     the crowd, the bench and most slow-motion replays show far less grass.
  2. Sample less when play is quiet. Broadcast cameras follow the ball, so when
     two frames in a row look almost the same, the ball has barely moved (slow
     build-up, a stoppage, a player down). In a quiet stretch we keep only every
     2nd frame (every 8 seconds instead of 4).

GUESSES (tune these after checking real film, see README):
  - MIN_GRASS_SHARE: 0.35 is a starting guess. Wide shots are usually 45-70%
    grass; close-ups usually under 20%. Lower it if wide frames get dropped.
  - The green color range assumes a normal, sunny-or-floodlit grass pitch.
    Very dark, yellowish or artificial pitches may need a different range.
  - QUIET_RATIO: a frame counts as "quiet" when it changed less than half as
    much as a typical frame in this video. Also a guess.
  - Replays shot from the wide camera angle look like live play and will NOT be
    caught. That is a known gap; Claude can still mark them view="replay".

Every kept frame carries two numbers so the stats stay fair:
  - weight: how many 4-second frames of live play it stands for (1, or 2 in a
    quiet stretch). Heat maps and possession use it, so quiet stretches are not
    under-counted just because we looked at fewer frames.
  - covers_seconds: all video time until the next kept frame, including skipped
    close-ups. "Minutes analyzed" and per-90 numbers use it.
"""
from statistics import median

import numpy as np
from PIL import Image

# ----- settings (guesses, see above) -----
MIN_GRASS_SHARE = 0.35      # below this share of green pixels -> close-up / replay
QUIET_RATIO = 0.5           # change below this x the typical change -> quiet
QUIET_KEEP_EVERY = 2        # in a quiet stretch keep 1 frame out of this many
THUMB_SIZE = (96, 54)       # frames are shrunk to this before measuring (fast)

# Grass in Pillow's HSV scale (each channel 0-255): hue ~ yellow-green to green.
GRASS_HUE = (35, 110)
GRASS_MIN_SAT = 50
GRASS_MIN_VAL = 40


# ---------- measuring one frame ----------

def _thumb(path):
    """Small copy of a frame, as a numpy array (fast to measure)."""
    return Image.open(path).convert("RGB").resize(THUMB_SIZE)


def grass_share(img):
    """Share (0-1) of pixels that look like pitch grass."""
    h, s, v = [np.asarray(c) for c in img.convert("HSV").split()]
    grass = (h >= GRASS_HUE[0]) & (h <= GRASS_HUE[1]) & (s >= GRASS_MIN_SAT) & (v >= GRASS_MIN_VAL)
    return float(grass.mean())


def change_between(img_a, img_b):
    """How different two frames look (average gray-level difference, 0-255)."""
    a = np.asarray(img_a.convert("L"), dtype=np.int16)
    b = np.asarray(img_b.convert("L"), dtype=np.int16)
    return float(np.abs(a - b).mean())


# ---------- choosing frames ----------

def measure(frames):
    """Grass share for every frame, and the change from the previous one.

    `frames` is a list of (path, video_seconds). Returns a list of dicts.
    """
    out, prev = [], None
    for path, seconds in frames:
        img = _thumb(path)
        out.append({"path": path, "seconds": seconds, "grass": grass_share(img),
                    "change": change_between(prev, img) if prev is not None else None})
        prev = img
    return out


def select_frames(frames, interval, skip_cutaways=True, thin_quiet=True):
    """Decide which frames to keep.

    Returns (kept, skipped):
      kept    = list of {"path", "seconds", "weight", "covers_seconds"}
      skipped = list of {"path", "seconds", "reason"} (reason: cutaway | quiet)
    """
    if not frames:
        return [], []
    info = measure(frames)
    for f in info:
        f["cutaway"] = skip_cutaways and f["grass"] < MIN_GRASS_SHARE

    # "Typical" change = median over wide frames that follow another wide frame
    # (a cut from close-up to wide is a huge change and would skew it).
    changes = [f["change"] for i, f in enumerate(info)
               if i and f["change"] is not None and not f["cutaway"] and not info[i - 1]["cutaway"]]
    quiet_limit = QUIET_RATIO * median(changes) if (thin_quiet and changes) else -1

    kept, skipped, quiet_run = [], [], 0
    for i, f in enumerate(info):
        if f["cutaway"]:
            skipped.append({"path": f["path"], "seconds": f["seconds"], "reason": "cutaway"})
            quiet_run = 0
            continue
        prev_wide = i and not info[i - 1]["cutaway"]
        is_quiet = prev_wide and f["change"] is not None and f["change"] < quiet_limit
        quiet_run = quiet_run + 1 if is_quiet else 0
        # In a quiet stretch drop all but every QUIET_KEEP_EVERY-th frame; the
        # kept one before it takes over the dropped frame's weight.
        if quiet_run and quiet_run % QUIET_KEEP_EVERY != 0 and kept:
            kept[-1]["weight"] += 1
            skipped.append({"path": f["path"], "seconds": f["seconds"], "reason": "quiet"})
            continue
        kept.append({"path": f["path"], "seconds": f["seconds"], "weight": 1})

    _add_covers(kept, info[-1]["seconds"] + interval)
    return kept, skipped


def _add_covers(kept, end_seconds):
    """Video time from each kept frame up to the next one (or the segment end)."""
    for a, b in zip(kept, kept[1:] + [None]):
        a["covers_seconds"] = round((b["seconds"] if b else end_seconds) - a["seconds"], 1)


def summary(n_total, kept, skipped):
    """One-line plain-language summary of what the filter did."""
    cut = sum(s["reason"] == "cutaway" for s in skipped)
    quiet = sum(s["reason"] == "quiet" for s in skipped)
    pct = 100 * (1 - len(kept) / n_total) if n_total else 0
    return (f"Filter: kept {len(kept)} of {n_total} frames ({pct:.0f}% fewer). "
            f"Skipped {cut} close-up/replay frames and {quiet} quiet-play frames.")
