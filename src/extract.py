"""Frame extraction and grid building.

Two modes (pick with --mode, default "regular"):

regular   Pass 1: one frame every 4 seconds, 2x2 grids (4 frames per image).
          Pass 2: one frame every second around key moments.
fast      For full games on a Pro plan: about 4-6x fewer images for Claude.
          Pass 1: one frame every 8 seconds, 3x3 grids (9 frames per image).
          Pass 2: one frame every 2 seconds, one 3x3 grid per key moment.
          Trade-off: the ball and shirt numbers are smaller in each cell, and
          short events between frames are easier to miss.

Both modes look at the whole game in Pass 1. Which moments get a Pass 2 close
look is decided in src/moment_finder.py: goals, the coach's own times
(`must_see`), logged events in the coach's focus areas (`focus`), and in fast
mode also crowd-noise spikes and replays.

Before grids are built, src/frame_filter.py drops close-ups/replays (both passes)
and thins out quiet play (Pass 1 only), so Claude looks at fewer images.
Use --no-filter to keep every frame.

Usage:
    python -m src.extract --game GAME_ID               # Pass 1, full game
    python -m src.extract --game GAME_ID --minutes 5   # Pass 1, first 5 min
    python -m src.extract --game GAME_ID --pass 2      # Pass 2 key moments
    python -m src.extract --game GAME_ID --no-filter   # keep every frame
    python -m src.extract --game GAME_ID --mode fast   # full game, fewer images
    python -m src.extract --game GAME_ID --pass 2      # (uses Pass 1's mode)
"""
import argparse
import json
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageFont

from src import config, ffmpeg_tools, frame_filter, moment_finder

# Settings per mode (see the module docstring).
MODES = {
    "regular": {
        "pass1_interval": 4,     # seconds between Pass 1 frames
        "pass2_interval": 1,     # seconds between Pass 2 frames
        "pass2_before": 15,      # seconds of film before a key moment
        "pass2_after": 10,       # ... and after it
        "grid_cols": 2,          # 2x2 = 4 frames per grid image
        "frame_width": 768,      # pixels per frame
        "grids_per_batch": 25,
        "fast_sources": False,   # add sound + replay moments to Pass 2?
    },
    "fast": {
        "pass1_interval": 8,
        "pass2_interval": 2,
        "pass2_before": 12,      # 12s before + 5s after at 2s = 9 frames = 1 grid
        "pass2_after": 5,
        "grid_cols": 3,          # 3x3 = 9 frames per grid image
        "frame_width": 528,      # 3 x 528 = 1584 px, about the most Claude reads
        "grids_per_batch": 10,
        "fast_sources": True,
    },
}
# The website's default: looks often enough to see every kickoff, which is how goals are found.
MODES["close"] = dict(MODES["fast"], pass1_interval=2)
DEFAULT_MODE = "regular"
MODE_ALIASES = {"standard": "regular"}   # older manifests used "standard"
MERGE_GAP = 20          # key moments closer than this share one window

# Kept for older code: the regular mode's numbers.
PASS1_INTERVAL = MODES["regular"]["pass1_interval"]
PASS2_INTERVAL = MODES["regular"]["pass2_interval"]
FRAME_WIDTH = MODES["regular"]["frame_width"]
GRID_SIZE = 4

ROW_NAMES = {2: ["top", "bottom"], 3: ["top", "middle", "bottom"]}
COL_NAMES = {2: ["left", "right"], 3: ["left", "middle", "right"]}


def cell_names(cols):
    """Names for the cells of a cols x cols grid, reading order ("top-left", ...)."""
    names = [f"{r}-{c}" for r in ROW_NAMES[cols] for c in COL_NAMES[cols]]
    return ["center" if n == "middle-middle" else n for n in names]


CELL_NAMES = cell_names(2)


# ---------- ffmpeg helpers ----------

def video_duration(path):
    """Length of a video in seconds."""
    seconds, messages = ffmpeg_tools.probe(path)
    if seconds is None:
        raise ValueError(f"can't find the video's length ({messages.strip()[-200:]})")
    return seconds


def extract_segment(video, start, duration, interval, out_dir, prefix,
                    width=FRAME_WIDTH):
    """Pull one frame every `interval` seconds from [start, start+duration).

    Returns a list of (image_path, video_seconds).
    (Times assume the video has a frame at least every `interval` seconds.)
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = out_dir / f"{prefix}_%05d.jpg"
    # Keep the first frame at or after every `interval` seconds, so each image's
    # time is exact (the fps filter would shift frames by up to a few seconds).
    select = f"select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{interval - 0.01})'"
    subprocess.run(
        [ffmpeg_tools.ffmpeg_exe(), "-loglevel", "error", "-y",
         "-ss", f"{start:.2f}", "-i", str(video), "-t", f"{duration:.2f}",
         "-vf", f"{select},scale={width}:-2", "-fps_mode", "vfr", "-q:v", "4",
         str(pattern)],
        check=True,
    )
    files = sorted(out_dir.glob(f"{prefix}_*.jpg"))
    return [(f, start + i * interval) for i, f in enumerate(files)]


# ---------- grid building ----------

def _font(size):
    """A readable font, falling back to Pillow's built-in one."""
    for name in ["/System/Library/Fonts/Helvetica.ttc", "Arial.ttf", "DejaVuSans.ttf"]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def cell_label(game, video_s):
    """Label like "12:34 | 1H 10'" (video time, half, game minute)."""
    half = config.half_for(game, video_s)
    half_txt = {0: "break", 1: "1H", 2: "2H"}[half]
    minute = int(config.game_minute(game, video_s))
    return f"{config.format_time(video_s)} | {half_txt} {minute}'"


def build_grid(frames, game, out_path, cols=2):
    """Combine up to cols x cols frames into one image, each labeled with its time.

    `frames` is a list of dicts with at least "path" and "seconds".
    """
    images = [Image.open(f["path"]) for f in frames]
    w, h = images[0].size
    grid = Image.new("RGB", (w * cols, h * cols), "black")
    draw = ImageDraw.Draw(grid)
    font = _font(28 if cols == 2 else 22)
    for i, (img, frame) in enumerate(zip(images, frames)):
        x, y = (i % cols) * w, (i // cols) * h
        grid.paste(img, (x, y))
        label = cell_label(game, frame["seconds"])
        box = draw.textbbox((x + 8, y + 8), label, font=font)
        draw.rectangle((box[0] - 6, box[1] - 4, box[2] + 6, box[3] + 4), fill="black")
        draw.text((x + 8, y + 8), label, fill="yellow", font=font)
    grid.save(out_path, quality=80)


def build_batches(frames, game, pass_dir, mode=DEFAULT_MODE):
    """Turn a frame list into grids and batches. Returns the manifest batches."""
    cols = MODES[mode]["grid_cols"]
    per_grid = cols * cols
    per_batch = MODES[mode]["grids_per_batch"]
    names = cell_names(cols)
    grids = [frames[i:i + per_grid] for i in range(0, len(frames), per_grid)]
    batches = []
    for b in range(0, len(grids), per_batch):
        batch_no = len(batches) + 1
        batch_dir = pass_dir / f"batch_{batch_no:03d}"
        batch_dir.mkdir(parents=True, exist_ok=True)
        entries = []
        for g, grid_frames in enumerate(grids[b:b + per_batch], start=1):
            grid_path = batch_dir / f"grid_{g:03d}.jpg"
            build_grid(grid_frames, game, grid_path, cols)
            entries.append({
                "grid": str(grid_path.relative_to(config.ROOT)),
                "cells": [_cell_info(game, names[i], f)
                          for i, f in enumerate(grid_frames)],
            })
        batches.append({"batch": batch_no, "grids": entries})
    return batches


def _cell_info(game, cell, frame):
    video_s = frame["seconds"]
    return {
        "cell": cell,
        "timestamp": config.format_time(video_s),
        "video_seconds": round(video_s, 1),
        "half": config.half_for(game, video_s),
        "game_minute": round(config.game_minute(game, video_s), 1),
        "weight": frame.get("weight", 1),
        "covers_seconds": frame.get("covers_seconds"),
    }


# ---------- Pass 1 ----------

def pass1_segments(game, duration, minutes=None):
    """The (start, length) stretches of video to scan: each half, no break."""
    kickoff = game["kickoff_s"]
    duration = min(duration, game.get("game_end_s") or duration)
    if minutes:
        return [(kickoff, min(minutes * 60, duration - kickoff))]
    second = game["second_half_start_s"]
    first_end = game["first_half_end_s"] or second or duration
    segments = [(kickoff, first_end - kickoff)]
    if second is not None:
        segments.append((second, duration - second))
    return segments


def run_pass1(game, minutes=None, use_filter=True, mode=DEFAULT_MODE):
    settings = MODES[mode]
    interval = settings["pass1_interval"]
    video = config.video_path(game)
    pass_dir = _fresh_dir(game, "pass1")
    raw_dir = pass_dir / "raw"
    n_total, kept, skipped = 0, [], []
    for i, (start, length) in enumerate(pass1_segments(game, video_duration(video), minutes)):
        raw = extract_segment(video, start, length, interval, raw_dir, f"seg{i + 1}",
                              settings["frame_width"])
        n_total += len(raw)
        # Filter each half on its own so no frame "covers" the halftime break.
        k, s = frame_filter.select_frames(raw, interval,
                                          skip_cutaways=use_filter, thin_quiet=use_filter)
        kept += k
        skipped += s
    batches = build_batches(kept, game, pass_dir, mode)
    _write_manifest(game, pass_dir, 1, interval, batches, minutes=minutes,
                    filter_info=_filter_info(use_filter, n_total, kept, skipped), mode=mode)
    _save_skipped_preview(skipped, game, pass_dir)
    print(frame_filter.summary(n_total, kept, skipped))
    print(f"Pass 1 ({mode} mode): {len(kept)} frames -> "
          f"{sum(len(b['grids']) for b in batches)} grid images for Claude "
          f"in {len(batches)} batches")


# ---------- Pass 2 ----------

def key_moments(game, mode=DEFAULT_MODE, moments=None, notes=None):
    """Video windows worth a closer look: list of {"start", "end", "why"}.

    `moments` (from moment_finder.all_moments) can be passed in; otherwise it
    is worked out here. Moments closer than MERGE_GAP share one window, and
    "why" lists every reason the window was picked (goal, coach, shot, sound...).
    """
    settings = MODES[mode]
    if moments is None:
        moments = moment_finder.all_moments(game, settings["fast_sources"], notes=notes)
    merged = []
    for m in sorted(moments, key=lambda m: m["seconds"]):
        if merged and m["seconds"] - merged[-1][-1]["seconds"] <= MERGE_GAP:
            merged[-1].append(m)
        else:
            merged.append([m])
    before, after = settings["pass2_before"], settings["pass2_after"]
    return [{"start": group[0]["seconds"] - before, "end": group[-1]["seconds"] + after,
             "why": sorted({m["why"] for m in group})} for group in merged]


def limit_windows(windows, max_windows):
    """At most `max_windows` windows: goal/coach ones first, then evenly spread others."""
    if not max_windows or len(windows) <= max_windows:
        return windows
    must = [w for w in windows if {"goal", "coach"} & set(w["why"])][:max_windows]
    rest = [w for w in windows if w not in must]
    room = max_windows - len(must)
    if room > 0 and rest:
        step = len(rest) / room
        must += [rest[int(i * step)] for i in range(room)]
    return sorted(must, key=lambda w: w["start"])


def pass1_mode(game):
    """The mode Pass 1 was run in (so Pass 2 can match it)."""
    path = config.FRAMES_DIR / game["id"] / "pass1" / "manifest.json"
    if path.exists():
        mode = json.loads(path.read_text(encoding="utf-8")).get("mode", DEFAULT_MODE)
        return MODE_ALIASES.get(mode, mode)
    return DEFAULT_MODE


def pass2_windows(game, mode=None, fast_sources=None, max_windows=None, notes=None):
    """The key-moment windows Pass 2 would use, without making any pictures.
    `fast_sources` (sound + replays) defaults to the mode's setting; `max_windows`
    caps how many are kept (goals and the coach's own times first, then the rest
    spread over the game)."""
    mode = mode or pass1_mode(game)
    if fast_sources is None:
        fast_sources = MODES[mode]["fast_sources"]
    moments = moment_finder.all_moments(game, fast_sources, notes=notes)
    return limit_windows(key_moments(game, mode, moments=moments), max_windows)


def run_pass2(game, use_filter=True, mode=None, fast_sources=None, max_windows=None,
              windows=None):
    """Build the close-look grids for `windows` (default: pass2_windows)."""
    mode = mode or pass1_mode(game)
    settings = MODES[mode]
    interval = settings["pass2_interval"]
    video = config.video_path(game)
    pass_dir = _fresh_dir(game, "pass2")
    batches, n_total, all_kept, all_skipped, notes = [], 0, [], [], []
    if windows is None:
        windows = pass2_windows(game, mode, fast_sources, max_windows, notes=notes)
    for note in notes:
        print(note)
    for i, window in enumerate(windows, start=1):
        start, end = max(0.0, window["start"]), window["end"]
        raw = extract_segment(video, start, end - start, interval,
                              pass_dir / "raw", f"moment{i:03d}", settings["frame_width"])
        n_total += len(raw)
        # Pass 2 needs every moment of live play, so only close-ups/replays go.
        frames, skipped = frame_filter.select_frames(raw, interval,
                                                     skip_cutaways=use_filter, thin_quiet=False)
        all_kept += frames
        all_skipped += skipped
        if not frames:
            continue
        moment_batches = build_batches(frames, game, pass_dir / f"moment_{i:03d}", mode)
        grids = [g for b in moment_batches for g in b["grids"]]
        batches.append({"batch": i, "window": [config.format_time(start),
                                               config.format_time(end)],
                        "why": window["why"], "grids": grids})
    _write_manifest(game, pass_dir, 2, interval, batches,
                    filter_info=_filter_info(use_filter, n_total, all_kept, all_skipped),
                    mode=mode, windows=windows)
    _save_skipped_preview(all_skipped, game, pass_dir)
    print(frame_filter.summary(n_total, all_kept, all_skipped))
    print(f"Pass 2 ({mode} mode): {len(batches)} key moments, "
          f"{sum(len(b['grids']) for b in batches)} grid images for Claude")
    print("Why they were picked: " + _why_summary(batches))


def _why_summary(batches):
    """ "shot x4, sound x6, coach x2" """
    counts = {}
    for b in batches:
        for why in b["why"]:
            counts[why] = counts.get(why, 0) + 1
    return ", ".join(f"{k} x{v}" for k, v in sorted(counts.items())) or "nothing"


# ---------- shared ----------

def _fresh_dir(game, name):
    """Empty frames/<game>/<pass>/ so old frames never mix with new ones."""
    path = config.FRAMES_DIR / game["id"] / name
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def _write_manifest(game, pass_dir, pass_no, interval, batches, minutes=None,
                    filter_info=None, mode=DEFAULT_MODE, windows=None):
    manifest = {"game": game["id"], "pass": pass_no, "mode": mode,
                "interval_seconds": interval,
                "minutes_limit": minutes, "filter": filter_info, "batches": batches}
    if windows is not None:          # Pass 2: the moments asked for, to spot changes later
        manifest["windows"] = windows
    (pass_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))


def _filter_info(used, n_total, kept, skipped):
    """What the frame filter did, saved in the manifest so it can be checked later."""
    return {
        "used": used,
        "frames_extracted": n_total,
        "frames_kept": len(kept),
        "skipped": [{"timestamp": config.format_time(s["seconds"]), "reason": s["reason"]}
                    for s in skipped],
    }


def _save_skipped_preview(skipped, game, pass_dir, max_frames=48):
    """A contact sheet of skipped frames (skipped_preview.jpg), for YOU to check.

    Only you look at this, not Claude, so it costs no usage. If you see a wide
    shot of live play in it, the filter is too strict (see frame_filter.py).
    """
    if not skipped:
        return
    step = max(1, len(skipped) // max_frames)    # spread picks over the whole game
    picks = skipped[::step][:max_frames]
    thumb_w, cols = 256, 6
    first = Image.open(picks[0]["path"])
    thumb_h = int(first.height * thumb_w / first.width)
    rows = (len(picks) + cols - 1) // cols
    sheet = Image.new("RGB", (thumb_w * cols, thumb_h * rows), "black")
    draw = ImageDraw.Draw(sheet)
    font = _font(16)
    for i, s in enumerate(picks):
        x, y = (i % cols) * thumb_w, (i // cols) * thumb_h
        sheet.paste(Image.open(s["path"]).resize((thumb_w, thumb_h)), (x, y))
        label = f"{config.format_time(s['seconds'])} {s['reason']}"
        draw.rectangle((x, y, x + 8 + 9 * len(label), y + 22), fill="black")
        draw.text((x + 4, y + 2), label, fill="yellow", font=font)
    sheet.save(pass_dir / "skipped_preview.jpg", quality=80)


def main():
    parser = argparse.ArgumentParser(description="Extract frames and build grids.")
    parser.add_argument("--game", required=True, help="game id from games.yaml")
    parser.add_argument("--pass", dest="pass_no", type=int, default=1, choices=[1, 2])
    parser.add_argument("--minutes", type=float, help="only the first N minutes (Pass 1)")
    parser.add_argument("--no-filter", action="store_true",
                        help="keep every frame (no close-up/replay or quiet-play skipping)")
    parser.add_argument("--mode", choices=sorted(MODES),
                        help="regular (default for Pass 1) or fast (full games, ~4-6x fewer "
                             "images). Pass 2 uses Pass 1's mode unless you set this.")
    parser.add_argument("--config", default=str(config.GAMES_FILE))
    args = parser.parse_args()
    game = config.get_game(config.load_config(args.config), args.game)
    if not config.video_path(game).exists():
        raise SystemExit(f"Video not found: {config.video_label(game)}")
    if args.pass_no == 1:
        run_pass1(game, args.minutes, use_filter=not args.no_filter,
                  mode=args.mode or DEFAULT_MODE)
    else:
        run_pass2(game, use_filter=not args.no_filter, mode=args.mode)


if __name__ == "__main__":
    main()
