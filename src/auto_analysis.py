"""One button, whole game: video -> moment log, with no copy-paste and no AI service.

    run(game, mode="fast", minutes=None, progress=print)

Steps (each reports progress so the app can show a bar):
  1. Read the video a frame at a time (every 4 s in regular mode, every 8 s in
     fast mode, the same as before), straight from ffmpeg (nothing is written
     to disk but the measurements).
  2. Measure each frame (src/tracking.py `observe`). Saved after every frame
     in frames/GAME_ID/tracking/observations.jsonl, so stopping and pressing
     Analyze again picks up where it left off.
  3. Learn the camera and the kits from all frames, turn every frame into a
     log entry, add turnovers and presses, and save the log in logs/ exactly
     like the hand-written logs (so stats, reports and the app work unchanged).
  4. A team check picture (frames/GAME_ID/tracking/team_check.jpg) shows the
     boxes in the colors the app thinks each team wears, so a wrong guess is
     easy to spot.

Command line:
    python -m src.auto_analysis --game GAME_ID [--mode fast|regular] [--minutes 5]
"""
import argparse
import json
import re
import subprocess
import time

import numpy as np

from src import analyzer, config, extract, ffmpeg_tools, tracking
from src.detector import Detector

MAX_WIDTH = 1600          # frames are shrunk to at most this width before measuring
MEASURE_VERSION = 3       # bump when tracking.observe changes, so old measurements are redone
BATCH_SIZE = 50           # log entries saved per "batch" (progress file counts these)


class AnalysisError(RuntimeError):
    """Something the coach can fix; the message says what."""


# ---------- reading frames ----------

def video_size(path):
    """(width, height) of the video's picture."""
    _, messages = ffmpeg_tools.probe(path)
    match = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", messages)
    if not match:
        raise AnalysisError("Couldn't read the video's picture size. Is it a real video file?")
    return int(match.group(1)), int(match.group(2))


def frame_times(game, duration, interval, minutes=None):
    """Video times to look at: every `interval` s through each half (no break)."""
    times = []
    for start, length in extract.pass1_segments(game, duration, minutes):
        times += list(np.arange(start, start + max(0.0, length), interval))
    return [round(float(t), 1) for t in times]


def read_frames(path, start, length, interval, width):
    """Yield (seconds, RGB frame) every `interval` s of [start, start+length)."""
    src_w, src_h = video_size(path)
    width = min(width, src_w) // 2 * 2
    height = int(round(src_h * width / src_w / 2)) * 2
    select = f"select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{interval - 0.01})'"
    cmd = [ffmpeg_tools.ffmpeg_exe(), "-loglevel", "error", "-ss", f"{start:.2f}",
           "-i", str(path), "-t", f"{length:.2f}", "-an",
           "-vf", f"{select},scale={width}:{height}", "-fps_mode", "vfr",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = width * height * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        i = 0
        while True:
            raw = proc.stdout.read(size)
            if len(raw) < size:
                break
            yield start + i * interval, np.frombuffer(raw, np.uint8).reshape(height, width, 3)
            i += 1
    finally:
        proc.kill()
        proc.wait()


# ---------- saved measurements ----------

def tracking_dir(game_id):
    return config.FRAMES_DIR / game_id / "tracking"


def load_observations(game_id):
    path = tracking_dir(game_id) / "observations.jsonl"
    if not path.exists():
        return {}
    obs = {}
    for line in path.read_text().splitlines():
        try:
            o = json.loads(line)
        except json.JSONDecodeError:            # a line cut off when the app stopped
            continue
        obs[o["seconds"]] = o
    return obs


def _settings_key(mode, minutes):
    return {"mode": mode, "minutes": minutes, "max_width": MAX_WIDTH,
            "measure_version": MEASURE_VERSION}


def _start_fresh_if_settings_changed(game_id, mode, minutes):
    folder = tracking_dir(game_id)
    folder.mkdir(parents=True, exist_ok=True)
    settings = folder / "settings.json"
    wanted = _settings_key(mode, minutes)
    if settings.exists() and json.loads(settings.read_text()) != wanted:
        (folder / "observations.jsonl").unlink(missing_ok=True)
    settings.write_text(json.dumps(wanted))


# ---------- the whole run ----------

def run(game, mode="fast", minutes=None, progress=None):
    """Analyze one game end to end. `progress(share 0-1, text)` is called often."""
    progress = progress or (lambda share, text: print(f"{share:5.0%} {text}"))
    path = config.video_path(game)
    if not path.exists():
        raise AnalysisError(f"Video not found: {config.video_label(game)}")
    interval = extract.MODES[mode]["pass1_interval"]
    duration = extract.video_duration(path)
    _start_fresh_if_settings_changed(game["id"], mode, minutes)

    progress(0.0, "Getting the player-finder ready (first time: a 35 MB download)...")
    detector = Detector()
    done = load_observations(game["id"])
    wanted = frame_times(game, duration, interval, minutes)
    todo = [t for t in wanted if t not in done]
    todo_times = set(todo)
    progress(len(done) / max(1, len(wanted)), f"Watching the game: {len(done)} of {len(wanted)} moments")

    out = (tracking_dir(game["id"]) / "observations.jsonl").open("a")
    started, count = time.time(), 0
    try:
        for start, length in extract.pass1_segments(game, duration, minutes):
            left_here = [t for t in todo if start <= t < start + length]
            if not left_here:
                continue
            # Start at the first moment not done yet (a restarted run skips ahead).
            first = left_here[0]
            for seconds, frame in read_frames(path, first, start + length - first,
                                              interval, MAX_WIDTH):
                seconds = round(seconds, 1)
                if seconds in done or seconds not in todo_times:
                    continue
                obs = tracking.observe(frame, detector, seconds)
                out.write(json.dumps(obs) + "\n")
                out.flush()
                done[seconds] = obs
                count += 1
                left = (len(todo) - count) * (time.time() - started) / count
                progress(len(done) / len(wanted) * 0.95,
                         f"Watching the game: {len(done)} of {len(wanted)} moments "
                         f"(about {_minutes_text(left)} left)")
    finally:
        out.close()

    progress(0.96, "Working out the teams, positions and events...")
    observations = [done[t] for t in sorted(done) if t in set(wanted)]
    summary = build_log(game, observations)
    save_team_check(game, observations, path)
    progress(1.0, "Done")
    return summary


def _minutes_text(seconds):
    return f"{max(1, round(seconds / 60))} min" if seconds >= 60 else "under a minute"


def build_log(game, observations):
    """Observations -> log entries saved in logs/GAME_ID.json (Pass 1, replaced)."""
    observations = tracking.clean_observations(observations)
    model = tracking.FilmModel(observations, game)
    if model.teams is None:
        raise AnalysisError("Couldn't find enough players in the video to tell the teams "
                            "apart. Is it a wide view of the whole pitch?")
    cells, raw = {}, []
    for obs in observations:
        s = obs["seconds"]
        half = config.half_for(game, s)
        ts = config.format_time(s)
        attacks = config.attacking_direction(game, half or 1)
        entry = tracking.frame_entry(obs, model, ts, attacks)
        entry["_seconds"], entry["_attacks"] = s, attacks
        raw.append(entry)
        cells[ts] = {"timestamp": ts, "video_seconds": s, "half": half,
                     "game_minute": round(config.game_minute(game, s), 1), "weight": 1,
                     "covers_seconds": None}
    tracking.add_events(raw)
    _add_covers(raw, cells, observations)

    entries = []
    for i, r in enumerate(raw):
        entries.append(analyzer.normalize_entry(r, game, 1, i // BATCH_SIZE + 1, cells))
        entries[-1]["source_detail"] = "tracking"
    n_batches = (len(entries) + BATCH_SIZE - 1) // BATCH_SIZE
    analyzer.replace_pass_log(game["id"], 1, entries, n_batches)
    _write_pass1_manifest(game, observations, entries)
    return summarize(entries, model)


def _write_pass1_manifest(game, observations, entries):
    """A Pass 1 manifest like extract.py writes (no grid pictures), so the
    close-look step can find replays (long runs of close-ups) and the mode."""
    times = [o["seconds"] for o in observations]
    gaps = [b - a for a, b in zip(times, times[1:])]
    interval = float(np.median(gaps)) if gaps else extract.MODES["fast"]["pass1_interval"]
    mode = next((m for m, v in extract.MODES.items() if v["pass1_interval"] == interval), "fast")
    wide = [e for e in entries if e["view"] == "wide"]
    skipped = [{"timestamp": e["timestamp"], "reason": "cutaway"}
               for e in entries if e["view"] != "wide"]
    manifest = {"game": game["id"], "pass": 1, "mode": mode, "interval_seconds": interval,
                "source": "tracking", "filter": {"used": True, "skipped": skipped},
                "batches": [{"batch": 1, "grids": [{"grid": None, "cells": [
                    {"timestamp": e["timestamp"], "video_seconds": e["video_seconds"]}
                    for e in wide]}]}]}
    folder = config.FRAMES_DIR / game["id"] / "pass1"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1))


# ---------- optional: Claude's close look at key moments ----------

MAX_CLOSE_LOOKS = 40       # most key moments sent to Claude per game (keeps the cost known)


GRIDS_PER_LOOK = 2         # most moments are one picture; merged ones can be two


def max_close_look_cost():
    """The most Claude's part can cost for one game (US$), shown before Analyze."""
    from src import claude_api
    return claude_api.estimate_cost(MAX_CLOSE_LOOKS * GRIDS_PER_LOOK, MAX_CLOSE_LOOKS)


def prepare_close_looks(game):
    """Find the key moments and build their pictures (free, no Claude yet).

    If the moments are the same as last time, the old pictures and Claude's
    finished answers are kept (nothing is paid for twice). If they changed
    (new film, new settings, a quick test followed by the full game), the old
    answers are dropped and the pictures are made again.
    Returns {"moments", "grids", "cost", "why"}.
    """
    from src import claude_api
    windows = extract.pass2_windows(game, fast_sources=True, max_windows=MAX_CLOSE_LOOKS)
    if _saved_windows(game["id"]) != json.loads(json.dumps(windows)):
        analyzer.replace_pass_log(game["id"], 2, [], 0)
        analyzer.clear_progress(game["id"], 2)
        extract.run_pass2(game, fast_sources=True, windows=windows)
    manifest = analyzer.load_manifest(game["id"], 2)
    grids = sum(len(b["grids"]) for b in manifest["batches"])
    return {"moments": len(manifest["batches"]), "grids": grids,
            "cost": claude_api.estimate_cost(grids, len(manifest["batches"])),
            "why": [b["why"] for b in manifest["batches"]]}


def _saved_windows(game_id):
    """The key-moment windows of the last Pass 2 pictures, or None."""
    path = config.FRAMES_DIR / game_id / "pass2" / "manifest.json"
    if not path.exists():
        return None
    return json.loads(path.read_text()).get("windows")


def send_close_looks(game, api_key, progress=None):
    """Send every key moment not done yet to Claude; save after each one.
    Stops before going over max_close_look_cost(), the price shown to the coach."""
    from src import claude_api
    progress = progress or (lambda share, text: print(f"{share:5.0%} {text}"))
    api = claude_api.ApiAnalyzer(api_key)
    manifest = analyzer.load_manifest(game["id"], 2)
    total = len(manifest["batches"])
    done = set(analyzer.load_progress(game["id"]).get("pass2", {}).get("done_batches", []))
    budget, planned, sent = max_close_look_cost(), 0.0, 0
    for i, batch in enumerate(manifest["batches"], start=1):
        planned += claude_api.estimate_cost(len(batch["grids"]), 1)
        if planned > budget:
            break
        if batch["batch"] in done:
            continue
        progress((i - 1) / total, f"Claude is looking at key moment {i} of {total} "
                                  f"({', '.join(batch['why'])}, {batch['window'][0]})")
        analyzer.save_batch(game, 2, batch["batch"], api)
        sent += 1
    progress(1.0, "Done")
    return {"moments": total, "sent": sent, "spent": api.spent(),
            "skipped": getattr(api, "declined", 0) + getattr(api, "unreadable", 0)}


def _add_covers(raw, cells, observations):
    """Each frame covers the time up to the next one (close-ups included)."""
    times = [o["seconds"] for o in observations]
    gaps = [b - a for a, b in zip(times, times[1:])]
    usual = float(np.median(gaps)) if gaps else 8.0
    for i, r in enumerate(raw):
        gap = times[i + 1] - times[i] if i + 1 < len(times) else usual
        cells[r["timestamp"]]["covers_seconds"] = round(min(gap, 3 * usual), 1)


def summarize(entries, model):
    """Plain numbers for the app to show after a run."""
    wide = [e for e in entries if e["view"] == "wide"]
    with_ball = [e for e in wide if "ball not seen" not in e["note"]]
    known = [e for e in wide if e["possession"] in ("analyzed_team", "other_team")]
    return {
        "frames": len(entries),
        "wide_frames": len(wide),
        "ball_seen_share": len(with_ball) / len(wide) if wide else 0.0,
        "possession_known_share": len(known) / len(wide) if wide else 0.0,
        "turnovers": sum(ev["type"] == "turnover" for e in entries for ev in e["events"]),
        "presses": sum(ev["type"] == "press" for e in entries for ev in e["events"]),
        "kits_look_alike": bool(model.teams and model.teams.kits_look_alike()),
        "team_colors": model.teams.group_rgb if model.teams else {},
    }


# ---------- team check picture ----------

TEAM_BOX_COLORS = {"analyzed_team": (40, 120, 255), "other_team": (255, 60, 60),
                   "referee": (255, 220, 0)}
BALL_COLOR = (255, 255, 255)


def save_team_check(game, observations, path, pictures=2):
    """A couple of frames with boxes: blue = analyzed team, red = other team,
    yellow = referees. Goalkeepers get their team's color and a "GK" tag;
    the ball gets a white circle."""
    import cv2
    observations = tracking.clean_observations(observations)
    model = tracking.FilmModel(observations, game)
    wide = [o for o in observations if tracking.is_wide(o)]
    if not wide or model.teams is None:
        return None
    picks = [wide[int(i)] for i in np.linspace(0, len(wide) - 1, pictures + 2)[1:-1]]
    tiles = []
    for obs in picks:
        frame = next(read_frames(path, obs["seconds"], 1.0, 1.0, MAX_WIDTH), (None, None))[1]
        if frame is None:
            continue
        half = config.half_for(game, obs["seconds"])
        tiles.append(draw_people(frame, obs, model, config.attacking_direction(game, half or 1)))
    if not tiles:
        return None
    out = tracking_dir(game["id"]) / "team_check.jpg"
    cv2.imwrite(str(out), cv2.cvtColor(np.vstack(tiles), cv2.COLOR_RGB2BGR),
                [cv2.IMWRITE_JPEG_QUALITY, 85])
    return out


def draw_people(frame, obs, model, attacks, width=1280):
    """One frame with a colored box on everyone on the pitch, scaled to `width`."""
    import cv2
    from src import pitch
    fit = pitch.scale_fit([p[:4] for p in obs["persons"]])
    aim = tracking.camera_aim(obs, model, fit) if fit else None
    spot = tracking._spotter(obs, fit, aim) if aim is not None else None
    img = frame.copy()
    for person in tracking.people(obs, model, spot, fit, attacks):
        color = TEAM_BOX_COLORS["referee" if person["role"] == "referee" else person["team"]]
        x, y, w, h = (int(v) for v in person["box"])
        cv2.rectangle(img, (x, y), (x + w, y + h), color, 3)
        if person["role"] == "goalkeeper":
            cv2.putText(img, "GK", (x, max(12, y - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
    for b in obs["balls"]:
        cx, cy = int(b[0] + b[2] / 2), int(b[1] + b[3] / 2)
        cv2.circle(img, (cx, cy), max(8, int(b[2])), BALL_COLOR, 2)
    return cv2.resize(img, (width, int(img.shape[0] * width / img.shape[1])))


def main():
    parser = argparse.ArgumentParser(description="Analyze a game automatically (free, local).")
    parser.add_argument("--game", required=True)
    parser.add_argument("--mode", choices=sorted(extract.MODES), default="fast")
    parser.add_argument("--minutes", type=float)
    parser.add_argument("--config", default=str(config.GAMES_FILE))
    args = parser.parse_args()
    game = config.get_game(config.load_config(args.config), args.game)
    print(json.dumps(run(game, args.mode, args.minutes), indent=2))


if __name__ == "__main__":
    main()
