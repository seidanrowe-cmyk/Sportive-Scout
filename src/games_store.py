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


# ---------- the coach's own film folder (read in place, never copied) ----------

def clean_folder_text(text):
    """Tidy a pasted folder path: strip spaces and the quotes that
    Windows "Copy as path" adds, and expand ~ to the home folder."""
    text = (text or "").strip().strip('"').strip("'").strip()
    return Path(text).expanduser() if text else None


def load_film_folder(settings_file=config.LOCAL_SETTINGS_FILE):
    """The film folder the coach picked last time, or None."""
    if not settings_file.exists():
        return None
    data = yaml.safe_load(settings_file.read_text()) or {}
    folder = data.get("film_folder")
    return Path(folder) if folder else None


def save_film_folder(folder, settings_file=config.LOCAL_SETTINGS_FILE):
    """Remember the film folder on this computer (keeps any other settings)."""
    data = {}
    if settings_file.exists():
        data = yaml.safe_load(settings_file.read_text()) or {}
    data["film_folder"] = str(folder)
    settings_file.write_text("# Settings for this computer only (not shared through git).\n"
                             + yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def folder_problem(folder):
    """Why a folder can't be used, in plain words, or None if it's fine."""
    if folder is None:
        return "Paste the folder's location first."
    if not folder.is_absolute():
        return "Paste the full location, starting with / on a Mac or a drive like G:\\ on Windows."
    if not folder.exists():
        return f"Can't find a folder at {folder}. Check the spelling, and that Google Drive is running."
    if not folder.is_dir():
        return "That's a file, not a folder. Paste the folder that holds the videos."
    return None


def list_folder_videos(folder, max_depth=2):
    """Videos in the coach's folder and its subfolders (2 levels down), newest first.

    Returns full paths. Only names and dates are read, so this is quick even
    when Google Drive keeps the videos online until they are opened.
    """
    found = []

    def walk(directory, depth):
        try:
            entries = list(directory.iterdir())
        except OSError:                          # no permission, Drive hiccup, ...
            return
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_dir() and depth < max_depth:
                walk(entry, depth + 1)
            elif entry.is_file() and entry.suffix.lower().lstrip(".") in VIDEO_TYPES:
                found.append(entry)

    walk(folder, 0)
    return sorted(found, key=_modified_time, reverse=True)


def _modified_time(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


def size_text(path):
    """ "5.3 GB" """
    try:
        size = path.stat().st_size
    except OSError:
        return "size unknown"
    return f"{size / 1024 ** 3:.1f} GB" if size >= 1024 ** 3 else f"{size / 1024 ** 2:.0f} MB"


def save_upload(uploaded_file, film_dir=config.FILM_DIR):
    """Copy a Streamlit upload into film/ and return the file name used."""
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
        "final_score": form.get("final_score", ""),
        "goal_times": [],
        "playoff": bool(form.get("playoff", False)),
        "opponent_strength": form.get("opponent_strength", "similar"),
        "notes": form.get("notes", ""),
    }


def add_game(entry, games_file=config.GAMES_FILE):
    """Write the entry into games.yaml (replacing one with the same id).

    Also fills in matchup.our_team / matchup.opponent from the entry's team
    name, and drops the example "Team A / Team B" entries. A copy of the old
    file is kept as games.yaml.bak.
    """
    data = {}
    if games_file.exists():
        data = yaml.safe_load(games_file.read_text()) or {}
        shutil.copy(games_file, games_file.with_name(games_file.name + ".bak"))

    games = [g for g in data.get("games") or [] if g.get("id") not in TEMPLATE_IDS]
    games = [g for g in games if g.get("id") != entry["id"]] + [entry]

    matchup = data.get("matchup") or {}
    role = "our_team" if entry["team_analyzed"] == "us" else "opponent"
    matchup[role] = entry["analyzed_team_name"]
    for key in ("our_team", "opponent"):          # clear leftover example names
        if matchup.get(key) in TEMPLATE_TEAMS and key != role:
            matchup[key] = ""

    data["matchup"] = {"our_team": matchup.get("our_team", ""),
                       "opponent": matchup.get("opponent", "")}
    data["games"] = games
    header = ("# Sportive Scout game info. Edited by the app's \"Add a game\" tab;\n"
              "# you can still edit it by hand (see CLAUDE.md for every field).\n\n")
    games_file.write_text(header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return entry["id"]


def update_game(game_id, fields, games_file=config.GAMES_FILE):
    """Change some fields of one saved game (like `focus` or `must_see`).

    Keeps games.yaml.bak like `add_game`. Returns False if the id is unknown.
    """
    data = yaml.safe_load(games_file.read_text()) or {}
    game = next((g for g in data.get("games") or [] if g.get("id") == game_id), None)
    if game is None:
        return False
    shutil.copy(games_file, games_file.with_name(games_file.name + ".bak"))
    game.update(fields)
    header = ("# Sportive Scout game info. Edited by the app's \"Add a game\" tab;\n"
              "# you can still edit it by hand (see CLAUDE.md for every field).\n\n")
    games_file.write_text(header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return True
