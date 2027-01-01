"""Adds a new game to games.yaml from the "Add a game" form in the app.

The app asks the coach a few plain questions (which video, which team is
yours, what color your team wears). This module turns those answers into a
games.yaml entry, so the rest of the pipeline (extract -> log -> report)
works exactly the same as when games.yaml is filled in by hand.
"""
import re
import shutil
from pathlib import Path

import yaml

from src import config

VIDEO_TYPES = ["mp4", "mov", "mkv", "avi", "m4v", "webm"]

# Plain kit colors a coach can pick from. Names (not hex codes) are stored,
# because the person reading the frames needs words like "red shirts".
KIT_COLORS = ["white", "black", "red", "dark blue", "light blue", "green", "yellow",
              "orange", "purple", "maroon", "gray", "pink", "gold", "navy"]

# The two example entries shipped in games.yaml. They are removed the first
# time a real game is added, so they don't clutter the progress tab.
TEMPLATE_IDS = {"team_a_game", "team_b_game"}
TEMPLATE_TEAMS = {"Team A", "Team B"}


def make_game_id(team_name, other_team_name, taken=()):
    """Short file-safe id like "lions_vs_eagles" (adds _2, _3 if taken)."""
    def slug(text):
        return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "team"
    base = f"{slug(team_name)}_vs_{slug(other_team_name)}"
    game_id, n = base, 2
    while game_id in taken:
        game_id, n = f"{base}_{n}", n + 1
    return game_id


def kit_description(shirt, shorts, details=""):
    """ "red shirts, white shorts (black sleeves)" """
    text = f"{shirt} shirts, {shorts} shorts"
    return f"{text} ({details.strip()})" if details and details.strip() else text


def list_videos(film_dir=config.FILM_DIR):
    """Video files already in film/, newest first."""
    if not film_dir.exists():
        return []
    files = [p for p in film_dir.iterdir() if p.suffix.lower().lstrip(".") in VIDEO_TYPES]
    return [p.name for p in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)]


# ---------- videos picked with Browse (read in place, never copied) ----------

def load_film_folder(settings_file=config.LOCAL_SETTINGS_FILE):
    """The folder of the video picked last time (Browse opens there), or None."""
    if not settings_file.exists():
        return None
    data = yaml.safe_load(settings_file.read_text(encoding="utf-8", errors="replace")) or {}
    folder = data.get("film_folder")
    return Path(folder) if folder else None


def save_film_folder(folder, settings_file=config.LOCAL_SETTINGS_FILE):
    """Remember the video folder on this computer (keeps any other settings)."""
    data = {}
    if settings_file.exists():
        data = yaml.safe_load(settings_file.read_text(encoding="utf-8", errors="replace")) or {}
    data["film_folder"] = str(folder)
    settings_file.write_text("# Settings for this computer only (not shared through git).\n"
                             + yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
                             encoding="utf-8")


def load_local_setting(key, settings_file=config.LOCAL_SETTINGS_FILE):
    """One value from local_settings.yaml (this computer only), or None."""
    if not settings_file.exists():
        return None
    return (yaml.safe_load(settings_file.read_text(encoding="utf-8", errors="replace")) or {}).get(key)


def save_local_setting(key, value, settings_file=config.LOCAL_SETTINGS_FILE):
    """Save (or with value None, forget) one value in local_settings.yaml."""
    data = {}
    if settings_file.exists():
        data = yaml.safe_load(settings_file.read_text(encoding="utf-8", errors="replace")) or {}
    if value is None:
        data.pop(key, None)
    else:
        data[key] = value
    settings_file.write_text("# Settings for this computer only (not shared through git).\n"
                             + yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
                             encoding="utf-8")


def size_text(path):
    """ "5.3 GB" """
    try:
        size = path.stat().st_size
    except OSError:
        return "size unknown"
    return f"{size / 1024 ** 3:.1f} GB" if size >= 1024 ** 3 else f"{size / 1024 ** 2:.0f} MB"


def save_upload(uploaded_file, film_dir=config.FILM_DIR):
    """Copy an uploaded clip into film/ and return the file name used.
    `uploaded_file` has a .name and can be read like an open file."""
    film_dir.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(uploaded_file.name).name)
    target = film_dir / name
    stem, n = target.stem, 2
    while target.exists():                       # never overwrite another video
        target = film_dir / f"{stem}_{n}{target.suffix}"
        n += 1
    with open(target, "wb") as out:
        uploaded_file.seek(0)
        shutil.copyfileobj(uploaded_file, out, length=16 * 1024 * 1024)
    return target.name


def build_entry(form):
    """Turn the form answers (a dict) into one games.yaml game entry."""
    return {
        "id": form["id"],
        "file": form["file"],
        "team_analyzed": form["team_analyzed"],          # us | opponent
        "analyzed_team_name": form["analyzed_team_name"],
        "other_team_name": form["other_team_name"],
        "kit_colors": {"analyzed_team": form["analyzed_kit"], "other_team": form["other_kit"]},
        "attacking_direction": form["attacking_direction"],
        "kickoff_time": form.get("kickoff_time") or "00:00",
        "first_half_end": form.get("first_half_end", ""),
        "second_half_start": form.get("second_half_start", ""),
        "game_end": form.get("game_end", ""),
        "final_score": form.get("final_score", ""),
        "goal_times": form.get("goal_times") or [],
        "playoff": bool(form.get("playoff", False)),
        "opponent_strength": form.get("opponent_strength", "similar"),
        "notes": form.get("notes", ""),
    }


HEADER = ("# Sportive Scout game info, written by the app's \"Add a game\" page.\n"
          "# You can still edit it by hand (see CLAUDE.md for every field).\n\n")


def _read(games_file):
    """games.yaml as plain data, without the shipped "Team A / Team B" examples."""
    data = (yaml.safe_load(games_file.read_text(encoding="utf-8", errors="replace")) or {}) if games_file.exists() else {}
    matchup = data.get("matchup") or {}
    names = {k: matchup.get(k) or "" for k in ("our_team", "opponent")}
    return {"matchup": {k: "" if v in TEMPLATE_TEAMS else v for k, v in names.items()},
            "games": [g for g in data.get("games") or [] if g.get("id") not in TEMPLATE_IDS]}


def _write(data, games_file):
    """Save games.yaml, keeping the old one as games.yaml.bak. Written to a side file
    first, so a crash halfway never leaves a half-written games.yaml."""
    if games_file.exists():
        shutil.copy(games_file, games_file.with_name(games_file.name + ".bak"))
    fresh = games_file.with_name(games_file.name + ".new")
    fresh.write_text(HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
                     encoding="utf-8")
    fresh.replace(games_file)


def add_game(entry, games_file=config.GAMES_FILE):
    """Save a game (replacing one with the same id) and point the matchup at it.

    Your own game sets our_team, and the other side becomes the opponent if none is
    picked yet. A scouting film sets the opponent.
    """
    data = _read(games_file)
    games = [entry if g.get("id") == entry["id"] else g for g in data["games"]]
    if entry not in games:
        games.append(entry)
    data["games"] = games
    matchup = data["matchup"]
    if entry["team_analyzed"] == "us":
        matchup["our_team"] = entry["analyzed_team_name"]
        matchup["opponent"] = matchup["opponent"] or entry.get("other_team_name") or ""
    else:
        matchup["opponent"] = entry["analyzed_team_name"]
    _write(data, games_file)
    return entry["id"]


def update_game(game_id, fields, games_file=config.GAMES_FILE):
    """Change some fields of one saved game. Renaming a team renames it in the
    matchup too. Returns False if the id is unknown."""
    data = _read(games_file)
    game = next((g for g in data["games"] if g.get("id") == game_id), None)
    if game is None:
        return False
    for key in ("analyzed_team_name", "other_team_name"):
        old, new = game.get(key), fields.get(key)
        if new and new != old:
            for role, name in data["matchup"].items():
                if name == old:
                    data["matchup"][role] = new
    game.update(fields)
    _write(data, games_file)
    return True


def delete_game(game_id, games_file=config.GAMES_FILE, logs_dir=None, frames_dir=None):
    """Forget a game: its entry, log and measurements. The video itself is never touched."""
    data = _read(games_file)
    if not any(g.get("id") == game_id for g in data["games"]):
        return False
    data["games"] = [g for g in data["games"] if g.get("id") != game_id]
    left = team_names(data["games"])
    for role, name in data["matchup"].items():
        if name not in left:
            data["matchup"][role] = ""
    _write(data, games_file)
    logs_dir, frames_dir = logs_dir or config.LOGS_DIR, frames_dir or config.FRAMES_DIR
    for name in (f"{game_id}.json", f"{game_id}_progress.json"):
        (logs_dir / name).unlink(missing_ok=True)
    shutil.rmtree(frames_dir / game_id, ignore_errors=True)
    return True


def team_names(games):
    """Every team in the saved games, once each, in the order they were added."""
    names = {}
    for g in games:
        for key in ("analyzed_team_name", "other_team_name"):
            if g.get(key):
                names.setdefault(g[key].strip().lower(), g[key].strip())
    return list(names.values())


def set_matchup(our_team, opponent, games_file=config.GAMES_FILE):
    """Choose which two teams the report is about."""
    data = _read(games_file)
    data["matchup"] = {"our_team": our_team, "opponent": opponent}
    _write(data, games_file)


def real_games(cfg):
    """Saved games, without the examples shipped in games.yaml."""
    return [g for g in cfg["games"] if g["id"] not in TEMPLATE_IDS]
