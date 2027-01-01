"""Moment finder: decide which stretches of film get a close look in Pass 2.

Pass 1 already looks at the WHOLE game (every 4s in regular mode, every 8s in
fast mode), so quiet plays are never skipped entirely. Pass 2 zooms in (more
frames per second) on moments worth a closer look. Those come from five
sources, and each Pass 2 window remembers which ones picked it ("why"):

  goal     Goals typed into games.yaml. Always used.
  coach    Times the coach typed in (`must_see` in games.yaml). Always used,
           so a coach can force a close look at any play, flashy or not.
  logged   Events Claude logged in Pass 1 that match the coach's focus areas
           (`focus` in games.yaml, see FOCUS_EVENTS). Default: shots only.
  sound    Fast mode only. Loud spikes in the game's sound (crowd roars,
           excited commentary). Skipped by itself when the sound is missing
           or muted (see `sound_problem`).
  replay   Fast mode only. A long run of close-ups/replays right after live
           play usually means the broadcast is replaying something. Works with
           no sound at all, because it only looks at the pictures.

All of this runs on your computer with simple math: no AI, no usage limits.

GUESSES (tune these after checking real film):
  - SOUND_MIN_SCORE 2.5, MUTED_LEVEL 30: see the functions below.
  - REPLAY_MIN_SECONDS 12: shorter runs of close-ups are usually just a
    throw-in or a player's face, not a replay.
  - Film with music laid over it is not detected as "no sound"; the sound
    moments will then be mostly random. Turn them off with `use_sound: false`
    in games.yaml.

Usage (to see what it finds before running Pass 2):
    python -m src.moment_finder --game GAME_ID
"""
import argparse
import json
import subprocess

import numpy as np

from src import config, ffmpeg_tools
from src.moments import open_goals

# Which logged Pass 1 events count for each focus area a coach can pick.
FOCUS_EVENTS = {
    "shots": {"shot", "goal"},
    "set_pieces": {"set_piece", "corner", "free_kick", "penalty"},
    "turnovers": {"turnover", "interception", "tackle"},
    "pressing": {"press"},
    "counters": {"counter"},
    "crosses_long_balls": {"cross", "long_ball"},
}
DEFAULT_FOCUS = ["shots"]

SAMPLE_RATE = 4000        # audio samples per second we decode (low = fast)
LOCAL_WINDOW = 61         # seconds around each second that count as "usual"
SOUND_MIN_SCORE = 2.5     # how far above usual a loud spike must be
MUTED_LEVEL = 30          # typical loudness below this (of 32768) = muted/silent
MIN_GAP = 30              # two sound/replay moments at least this far apart
SOUND_PER_90 = 20         # most sound moments per 90 minutes of play
REPLAY_MIN_SECONDS = 12   # close-up/replay run at least this long counts
REPLAY_PER_90 = 15        # most replay moments per 90 minutes of play


# ---------- sound ----------

def loudness_per_second(video, start=0.0, duration=None):
    """Loudness of every second of the video's sound, as a numpy array.

    Returns an empty array when the video has no sound track.
    """
    cmd = [ffmpeg_tools.ffmpeg_exe(), "-loglevel", "error", "-ss", f"{start:.2f}", "-i", str(video)]
    if duration:
        cmd += ["-t", f"{duration:.2f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"]
    out = subprocess.run(cmd, capture_output=True, check=False)
    samples = np.frombuffer(out.stdout, dtype=np.int16)
    n_seconds = len(samples) // SAMPLE_RATE
    if n_seconds == 0:
        return np.zeros(0)
    per_second = samples[:n_seconds * SAMPLE_RATE].reshape(n_seconds, SAMPLE_RATE)
    # Root-mean-square = the usual way to measure loudness.
    return np.sqrt((per_second.astype(np.float32) ** 2).mean(axis=1))


def sound_problem(loudness):
    """Why the sound can't be used, or None if it looks fine."""
    if len(loudness) == 0:
        return "the video has no sound track"
    if np.median(loudness) < MUTED_LEVEL:
        return "the sound is muted or almost silent"
    return None


def spike_scores(loudness):
    """How much louder each second is than the minute around it.

    Score = (loudness - local median) / local spread. Using the median and
    spread of the nearby minute means a loud stadium or a quiet commentator
    doesn't matter: only sudden jumps score high.
    """
    n = len(loudness)
    scores = np.zeros(n)
    half = LOCAL_WINDOW // 2
    for i in range(n):
        window = loudness[max(0, i - half):i + half + 1]
        med = np.median(window)
        spread = np.median(np.abs(window - med)) or 1.0
        scores[i] = (loudness[i] - med) / spread
    return scores


def pick_peaks(scores, max_count, min_score=SOUND_MIN_SCORE, min_gap=MIN_GAP):
    """The highest-scoring seconds, at least `min_gap` apart, best first.

    Returns a list of (second_index, score).
    """
    order = np.argsort(scores)[::-1]
    picked = []
    for i in order:
        if scores[i] < min_score or len(picked) >= max_count:
            break
        if all(abs(int(i) - p) >= min_gap for p, _ in picked):
            picked.append((int(i), float(scores[i])))
    return picked


def sound_moments(game, video=None):
    """Loud moments in each half: (list of {"seconds", "score"}, problem or None)."""
    from src.extract import pass1_segments, video_duration   # avoid a circular import
    video = video or config.video_path(game)
    segments = pass1_segments(game, video_duration(video))
    play_seconds = sum(length for _, length in segments) or 1
    budget = _per_game(SOUND_PER_90, play_seconds)
    found, all_loud = [], []
    for start, length in segments:
        loud = loudness_per_second(video, start, length)
        all_loud.append(loud)
        if sound_problem(loud):
            continue
        share = max(1, round(budget * length / play_seconds))
        found += [{"seconds": start + i, "score": round(s, 1)}
                  for i, s in pick_peaks(spike_scores(loud), share)]
    problem = sound_problem(np.concatenate(all_loud) if all_loud else np.zeros(0))
    return sorted(found, key=lambda m: m["seconds"]), problem


# ---------- replays (pictures only) ----------

def frame_timeline(manifest):
    """Every Pass 1 frame in time order as (seconds, is_cutaway).

    Uses the manifest only (kept frames + the filter's skipped list), so no
    images need to be opened again.
    """
    frames = [(c["video_seconds"], False)
              for b in manifest["batches"] for g in b["grids"] for c in g["cells"]]
    for s in (manifest.get("filter") or {}).get("skipped", []):
        frames.append((config.parse_time(s["timestamp"]), s["reason"] == "cutaway"))
    return sorted(frames)


def replay_moments(timeline, interval, play_seconds,
                   min_seconds=REPLAY_MIN_SECONDS, per_90=REPLAY_PER_90):
    """Live-play moments followed by a long run of close-ups/replays.

    `timeline` is a list of (seconds, is_cutaway). Returns a list of
    {"seconds", "replay_seconds"}: the last live frame before each long run
    (that's where the action was). Longest runs win when there are too many.
    """
    runs, run_start, last_live = [], None, None
    for seconds, cutaway in timeline + [(None, False)]:
        if cutaway:
            run_start = seconds if run_start is None else run_start
            continue
        if run_start is not None and last_live is not None:
            run_end = seconds if seconds is not None else timeline[-1][0] + interval
            if run_end - run_start >= min_seconds:
                runs.append({"seconds": last_live, "replay_seconds": round(run_end - run_start)})
        run_start = None
        if seconds is not None:
            last_live = seconds
    runs.sort(key=lambda r: r["replay_seconds"], reverse=True)
    picked = []
    for r in runs:
        if len(picked) >= _per_game(per_90, play_seconds):
            break
        if all(abs(r["seconds"] - p["seconds"]) >= MIN_GAP for p in picked):
            picked.append(r)
    return sorted(picked, key=lambda r: r["seconds"])


# ---------- Pass 1 log and the coach's own picks ----------

def focus_areas(game):
    """The coach's focus areas from games.yaml (unknown names are ignored)."""
    focus = game.get("focus") or DEFAULT_FOCUS
    return [f for f in focus if f in FOCUS_EVENTS]


def logged_moments(game, log):
    """Pass 1 log entries with an event in the coach's focus areas.

    Returns a list of {"seconds", "event"}.
    """
    wanted = set()
    for area in focus_areas(game):
        wanted |= FOCUS_EVENTS[area]
    out = []
    for entry in log:
        if entry.get("source") != "pass1":
            continue
        hits = [e["type"] for e in entry.get("events", []) if e["type"] in wanted]
        if hits:
            out.append({"seconds": entry["video_seconds"], "event": hits[0]})
    return out


# ---------- everything together ----------

def all_moments(game, fast, video=None, notes=None):
    """Every Pass 2 moment as a list of {"seconds", "why"}, in time order.

    `fast` turns on the sound and replay sources. Anything worth telling the
    coach (like "sound is muted, skipped") is added to the `notes` list.
    """
    notes = notes if notes is not None else []
    moments = [{"seconds": g["seconds"], "why": "goal"}
               for g in game["goal_times"] if g.get("seconds") is not None]
    moments += [{"seconds": config.parse_time(e["at"]), "why": "goal"}
                for e in open_goals(game, _logged_events(game))]
    moments += [{"seconds": s, "why": "coach"} for s in game.get("must_see_s", [])]

    log_file = config.LOGS_DIR / f"{game['id']}.json"
    log = json.loads(log_file.read_text(encoding="utf-8")) if log_file.exists() else []
    moments += [{"seconds": m["seconds"], "why": m["event"]} for m in logged_moments(game, log)]

    if fast and game.get("use_sound", True):
        found, problem = sound_moments(game, video)
        if problem:
            notes.append(f"Sound skipped: {problem}. Using replays, your focus areas "
                         "and your own times instead.")
        moments += [{"seconds": m["seconds"], "why": "sound"} for m in found]
    if fast:
        moments += [{"seconds": m["seconds"], "why": "replay"} for m in _replays_for(game)]
    return sorted(moments, key=lambda m: m["seconds"])


def _logged_events(game):
    path = config.LOGS_DIR / f"{game['id']}.json"
    log = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return [e for entry in log for e in entry.get("events", [])]


def _replays_for(game):
    """Replay moments from this game's Pass 1 manifest (none if not extracted)."""
    path = config.FRAMES_DIR / game["id"] / "pass1" / "manifest.json"
    if not path.exists():
        return []
    manifest = json.loads(path.read_text(encoding="utf-8"))
    timeline = frame_timeline(manifest)
    if not timeline:
        return []
    span = timeline[-1][0] - timeline[0][0]
    return replay_moments(timeline, manifest["interval_seconds"], span)


def _per_game(per_90, play_seconds):
    """Scale a per-90-minutes cap to this video's length (at least 1)."""
    return max(1, round(per_90 * play_seconds / (90 * 60)))


def main():
    from src.extract import MODES, cell_label, pass1_mode
    parser = argparse.ArgumentParser(description="List the moments Pass 2 will look at.")
    parser.add_argument("--game", required=True)
    parser.add_argument("--config", default=str(config.GAMES_FILE))
    args = parser.parse_args()
    game = config.get_game(config.load_config(args.config), args.game)
    mode = pass1_mode(game)
    notes = []
    moments = all_moments(game, MODES[mode]["fast_sources"], notes=notes)
    print(f"Mode: {mode}. Focus areas: {', '.join(focus_areas(game)) or 'none'}")
    for note in notes:
        print(note)
    if not moments:
        print("No key moments found yet.")
    for m in moments:
        print(f"{cell_label(game, m['seconds'])}  ({m['why']})")


if __name__ == "__main__":
    main()
