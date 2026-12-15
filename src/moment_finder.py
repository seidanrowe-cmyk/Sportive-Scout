"""Moment finder: guess where the big moments are from the game's SOUND.

This runs on your computer with simple math (no AI, no usage limits). When
something big happens (a shot, a save, a goal, a near miss) the crowd roars
and the commentator gets louder. So we measure how loud each second of the
video is and pick the loudest spikes compared to the minute around them.

Those spikes become extra Pass 2 windows, so Claude can look closely at the
key moments without having to watch the whole game second by second.

GUESSES (tune these after checking real film):
  - MIN_SCORE: a spike must be this many times "louder than usual" (measured
    in spread units, see `spike_scores`) to count. 2.5 is a starting guess.
  - MAX_PER_90: at most this many sound-based moments per 90 minutes, loudest
    first. Goals from games.yaml are always added on top.
  - Film with no sound, or with music laid over it, finds nothing useful.
    Then only goals from games.yaml and shots logged in Pass 1 are used.

Usage (to see what it finds before running Pass 2):
    python -m src.moment_finder --game GAME_ID
"""
import argparse
import subprocess

import numpy as np

from src import config

SAMPLE_RATE = 4000        # audio samples per second we decode (low = fast)
LOCAL_WINDOW = 61         # seconds around each second that count as "usual"
MIN_SCORE = 2.5           # how far above usual a spike must be
MIN_GAP = 30              # two moments must be at least this many seconds apart
MAX_PER_90 = 20           # most sound-based moments per 90 minutes of play


# ---------- reading the sound ----------

def loudness_per_second(video, start=0.0, duration=None):
    """Loudness of every second of the video's sound, as a numpy array.

    Returns an empty array when the video has no sound track.
    """
    cmd = ["ffmpeg", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", str(video)]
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


# ---------- finding spikes ----------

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


def pick_peaks(scores, max_count, min_score=MIN_SCORE, min_gap=MIN_GAP):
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


# ---------- per game ----------

def find_moments(game, video=None):
    """Loud moments in each half of a game, as a list of {"seconds", "score"}.

    Sorted by video time. Halftime is skipped, like in Pass 1.
    """
    from src.extract import pass1_segments, video_duration   # avoid a circular import
    video = video or config.FILM_DIR / game["file"]
    segments = pass1_segments(game, video_duration(video))
    play_seconds = sum(length for _, length in segments)
    budget = max(1, round(MAX_PER_90 * play_seconds / (90 * 60)))
    found = []
    for start, length in segments:
        loud = loudness_per_second(video, start, length)
        if len(loud) == 0:
            continue
        share = max(1, round(budget * length / play_seconds))
        found += [{"seconds": start + i, "score": round(s, 1)}
                  for i, s in pick_peaks(spike_scores(loud), share)]
    return sorted(found, key=lambda m: m["seconds"])


def main():
    parser = argparse.ArgumentParser(description="Find loud (likely key) moments.")
    parser.add_argument("--game", required=True)
    parser.add_argument("--config", default=str(config.GAMES_FILE))
    args = parser.parse_args()
    game = config.get_game(config.load_config(args.config), args.game)
    from src.extract import cell_label
    moments = find_moments(game)
    if not moments:
        print("No loud moments found (no sound track, or nothing stood out).")
    for m in moments:
        print(f"{config.format_time(m['seconds'])}  "
              f"{cell_label(game, m['seconds'])}  loudness score {m['score']}")


if __name__ == "__main__":
    main()
