"""Gets a game video from a Google Drive share link.

The coach copies the link in Google Drive (Share -> Copy link) and pastes it in
the app. A link to one video downloads that video. A link to a folder lists
the videos in it so the coach can pick one. Videos are saved in film/.

The video has to be shared as "Anyone with the link", because the app isn't
signed in to the coach's Google account.
"""
import re
from pathlib import Path
from urllib.parse import unquote

from src import config, video_check
from src.games_store import VIDEO_TYPES

NOT_SHARED = ("Google Drive wouldn't hand over this video. In Google Drive, right-click "
              "it (or its folder), click Share, change General access to "
              "\"Anyone with the link\", then copy the link again.")


def parse_link(link):
    """("file" | "folder", id) for a Google Drive link, or None if it isn't one."""
    link = (link or "").strip()
    if "drive.google.com" not in link and "docs.google.com" not in link:
        return None
    folder = re.search(r"/folders/([-\w]+)", link)
    if folder:
        return "folder", folder.group(1)
    file = re.search(r"/file/(?:u/\d+/)?d/([-\w]+)", link) or re.search(r"[?&]id=([-\w]+)", link)
    if file:
        return "file", file.group(1)
    return None


def list_folder_videos(folder_id):
    """Videos in a shared Drive folder: list of {"id", "name"} (nothing is downloaded)."""
    import gdown
    try:
        files = gdown.download_folder(id=folder_id, skip_download=True, quiet=True)
    except Exception as error:                     # gdown raises several kinds
        raise DriveError(_explain(error)) from error
    videos = [{"id": f.id, "name": f.path} for f in files or []
              if Path(f.path).suffix.lower().lstrip(".") in VIDEO_TYPES]
    return sorted(videos, key=lambda v: v["name"].lower())


def drive_name(file_id):
    """The film's real name on Google Drive, or None when Drive won't say. Asks for just
    the first byte. (Left to itself, gdown names a big film "download?id=...".)"""
    import requests
    try:
        reply = requests.get("https://drive.usercontent.google.com/download", stream=True,
                             params={"id": file_id, "export": "download", "confirm": "t"},
                             headers={"Range": "bytes=0-0"}, timeout=20)
        found = reply.headers.get("Content-Disposition", "")
        reply.close()
    except requests.RequestException:
        return None
    plain = re.search(r'filename="([^"]+)"', found)
    full = re.search(r"filename\*=UTF-8''([^;]+)", found)
    name = unquote(full.group(1)) if full else plain.group(1) if plain else ""
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip(". ") or None


def download_video(file_id, film_dir=config.FILM_DIR, progress=None):
    """Download one Drive video into film/ and return its file name.

    `progress(bytes_done, bytes_total)` is called as it goes. If the download
    stops halfway, running it again continues where it stopped.
    """
    import gdown
    film_dir.mkdir(parents=True, exist_ok=True)
    known = drive_name(file_id)
    if known and Path(known).suffix.lower().lstrip(".") not in VIDEO_TYPES:
        raise DriveError(f"That link is for {known}, which isn't a video.")
    target = str(film_dir / known) if known else str(film_dir) + "/"
    try:
        saved = gdown.download(id=file_id, output=target, quiet=True,
                               resume=True, progress=progress)
    except Exception as error:
        raise DriveError(_explain(error)) from error
    if not saved:
        raise DriveError(NOT_SHARED)
    name = Path(saved).name
    if Path(name).suffix.lower().lstrip(".") not in VIDEO_TYPES:
        # Big files can arrive under a made-up name ("download?id=..."). If it plays, keep it.
        if "?" not in name or video_check.video_problem(film_dir / name):
            raise DriveError(f"That link is for {name}, which isn't a video.")
        name = f"Drive film {file_id[:6]}.mp4"
        Path(saved).replace(film_dir / name)
    if video_check.missing_ffmpeg():          # can't check it; the Analyze step will say why
        return name
    problem = video_check.video_problem(film_dir / name)
    if problem:
        # Delete the broken file, or the next try would think it's already downloaded.
        (film_dir / name).unlink(missing_ok=True)
        raise DriveError(problem + " (The broken file was deleted.)")
    return name


class DriveError(Exception):
    """A Drive problem, already explained in plain words."""


BUSY = ("Google Drive is limiting downloads of this video right now. This happens a lot "
        "with big game films, even when the sharing is set up right. The quickest fix: open "
        "the video in Google Drive in your browser, click Download, then come "
        "back here and pick the downloaded file from the list. Or try this button again "
        "later (Google says it can take up to 24 hours).")

USE_BROWSER = ("You can still get it another way: open the video in Google Drive in your "
               "browser, click Download, then come back here and "
               "pick the downloaded file.")


def _google_reason(text):
    """The reason Google gave, out of gdown's longer "Failed to retrieve file url" message."""
    if "Failed to retrieve file url" not in text:
        return ""
    body = text.split("Failed to retrieve file url:", 1)[1]
    body = body.split("You may still be able to access the file", 1)[0]
    return " ".join(body.split())


def _explain(error):
    text = str(error)
    reason = _google_reason(text) or text
    if "Too many users" in reason or "quota" in reason.lower() or "try accessing the file again later" in reason:
        return BUSY
    if "Permission" in reason or "Cannot retrieve" in reason or "public link" in reason:
        return NOT_SHARED
    if "Max retries" in text or "ConnectionError" in type(error).__name__ or "timed out" in text:
        return "Couldn't reach Google Drive. Check the internet connection and try again."
    if "50 files" in text or "MaximumLimit" in type(error).__name__:
        return ("That folder has too many files for the app to list (the limit is 50). "
                "Paste a link to a smaller folder, or to the video itself.")
    first = reason.splitlines()[0][:300] if reason.strip() else type(error).__name__
    return f"Couldn't get the video from Google Drive. Google said: \"{first}\" " + USE_BROWSER
