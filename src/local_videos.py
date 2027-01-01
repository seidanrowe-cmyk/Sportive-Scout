"""Finds game videos already on this computer, so they can be read where they are.

A full game film is several GB. Sending it through the web page ("upload")
makes the browser push every byte to the app and the app keep it in memory,
then copy it: for a 6 GB film that can take longer than the game itself, or
never finish. The app runs on the coach's own computer, so it doesn't need
any of that: it can read the file straight from Downloads, the Desktop or the
Google Drive for desktop folder. This module finds those files, and cleans up
a location the coach pastes in.

Run alone to see what it finds:  python -m src.local_videos
"""
import os
import string
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from src import config
from src.games_store import VIDEO_TYPES

SMALLEST_GAME_BYTES = 20 * 1024 ** 2     # skip phone clips and previews under 20 MB
MAX_DEPTH = 3                             # folder, sub-folder, sub-sub-folder
SEARCH_SECONDS = 4.0                      # never make the page wait longer than this
SKIP_FOLDERS = {"library", "applications", "appdata", "node_modules", ".venv", "venv",
                "site-packages", "$recycle.bin", "system volume information", "photos library.photoslibrary"}


@dataclass
class FoundVideo:
    path: Path
    size: int
    modified: float

    def label(self, home=None):
        """ "U-High vs GW.mp4 · 6.0 GB · Downloads · Dec 15" """
        home = home or Path.home()
        folder = self.path.parent
        try:
            where = str(folder.relative_to(home)) or "home folder"
        except ValueError:
            where = str(folder)
        when = time.strftime("%b %d", time.localtime(self.modified))
        return f"{self.path.name} · {gb(self.size)} · {where} · {when}"


def gb(size):
    return f"{size / 1024 ** 3:.1f} GB" if size >= 1024 ** 3 else f"{size / 1024 ** 2:.0f} MB"


def places_to_look(home=None, film_folder=None):
    """Folders where a coach's game film usually is, most likely first."""
    home = Path(home) if home else Path.home()
    places = [config.FILM_DIR]
    if film_folder:
        places.append(Path(film_folder))
    places += [home / name for name in ("Downloads", "Desktop", "Movies", "Videos",
                                        "Documents", "Google Drive", "My Drive")]
    places += google_drive_folders(home)
    unique, seen = [], set()
    for place in places:
        key = str(place).lower()
        if key not in seen and place.is_dir():
            seen.add(key)
            unique.append(place)
    return unique


def google_drive_folders(home):
    """The Google Drive for desktop folder(s): ~/Library/CloudStorage on a Mac,
    a drive letter like G: on Windows."""
    found = []
    cloud = home / "Library" / "CloudStorage"
    if cloud.is_dir():
        for account in sorted(cloud.glob("GoogleDrive-*")):
            for name in ("My Drive", "Shared drives"):
                if (account / name).is_dir():
                    found.append(account / name)
    if sys.platform == "win32":
        for letter in string.ascii_uppercase[3:]:          # D: to Z:
            drive = Path(f"{letter}:/My Drive")
            try:
                if drive.is_dir():
                    found.append(drive)
            except OSError:
                pass
    return found


def find_videos(places, max_depth=MAX_DEPTH, time_limit=SEARCH_SECONDS):
    """Video files in `places` (and a few folders down), newest first.

    Only looks at file names and sizes, never opens a file, so it's quick even
    in a Google Drive folder whose files aren't downloaded yet. Stops after
    `time_limit` seconds and returns what it has.
    """
    deadline = time.monotonic() + time_limit
    found, seen = [], set()
    queue = [(Path(p), 0) for p in places]
    while queue and time.monotonic() < deadline:
        folder, depth = queue.pop(0)
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.startswith("."):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if depth < max_depth and name.lower() not in SKIP_FOLDERS:
                        queue.append((Path(entry.path), depth + 1))
                    continue
                if Path(name).suffix.lower().lstrip(".") not in VIDEO_TYPES:
                    continue
                stat = entry.stat()
            except OSError:
                continue
            # Anything a coach put in film/ themselves is listed, short clips too.
            if stat.st_size < SMALLEST_GAME_BYTES and folder != config.FILM_DIR:
                continue
            key = os.path.normcase(os.path.abspath(entry.path))
            if key not in seen:
                seen.add(key)
                found.append(FoundVideo(Path(entry.path), stat.st_size, stat.st_mtime))
    return sorted(found, key=lambda v: v.modified, reverse=True)


def clean_pasted_path(text):
    """Turn whatever the coach pasted into a file path.

    Handles quotes from Windows "Copy as path", file:// links, a path dragged
    into Terminal (spaces written as "\\ "), and ~ for the home folder.
    """
    text = (text or "").strip().strip('"').strip("'").strip()
    if text.lower().startswith("file://"):
        text = unquote(text[7:])
        if len(text) > 2 and text[0] == "/" and text[2] == ":":      # file:///C:/...
            text = text[1:]
    if os.sep == "/" and "\\ " in text:
        text = text.replace("\\ ", " ")
    return Path(text).expanduser() if text else None


def pasted_path_problem(path):
    """Why a pasted path isn't a usable video file, in plain words, or None."""
    if path is None:
        return None
    if not path.exists():
        return ("There's no file at that location. Check it's copied whole, "
                "including the folder names.")
    if path.is_dir():
        return "That's a folder. Paste the location of the video file inside it."
    if path.suffix.lower().lstrip(".") not in VIDEO_TYPES:
        return (f"That's a {path.suffix or 'file without an ending'}, not a video. "
                f"Sportive Scout reads {', '.join(VIDEO_TYPES)}.")
    return None


def in_google_drive(path):
    """True if the file is in the Google Drive for desktop folder."""
    text = str(path)
    return "GoogleDrive-" in text or "My Drive" in text or "Shared drives" in text


if __name__ == "__main__":
    for video in find_videos(places_to_look()):
        print(video.label())
