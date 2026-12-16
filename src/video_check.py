"""Checks that a video file can actually be read, and says why not in plain words.

A file can be named game.mp4 and still not be a video: a download that
stopped halfway, a web page Google Drive sent instead of the video, or a
computer without ffmpeg (the free program that reads video). Each of those
gets its own advice here, instead of a confusing error later.
"""
import platform
import shutil
import subprocess
from pathlib import Path

MIN_VIDEO_BYTES = 100 * 1024          # anything smaller can't be a game film


def missing_ffmpeg():
    """Install advice if ffmpeg / ffprobe isn't on this computer, else None."""
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return None
    how = {"Darwin": "In Terminal run `brew install ffmpeg` (needs Homebrew, brew.sh).",
           "Windows": "In PowerShell run `winget install ffmpeg`, then close and reopen "
                      "the terminal."}.get(platform.system(),
                                           "Run `sudo apt install ffmpeg`.")
    return ("This computer is missing ffmpeg, the free program the app uses to read "
            f"video. {how} Then restart the app.")


def video_problem(path):
    """Why `path` can't be read as a video, in plain words, or None if it's fine."""
    path = Path(path)
    if not path.exists():
        return f"The video isn't there: {path}"
    size = path.stat().st_size
    if size < MIN_VIDEO_BYTES and _looks_like_web_page(path):
        return web_page_problem()
    if size < MIN_VIDEO_BYTES:
        return ("The video file is almost empty, so the download probably stopped early. "
                "Get the video again.")
    if (problem := missing_ffmpeg()):
        return problem
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True)
    if result.returncode == 0 and result.stdout.strip() not in ("", "N/A"):
        return None
    detail = (result.stderr.strip().splitlines() or ["no details"])[-1]
    if "moov atom not found" in result.stderr:
        return ("The video file is incomplete (the download stopped early, or it was "
                "still uploading to Google Drive). Get the video again. "
                f"Size so far: {size / 1024 ** 3:.1f} GB.")
    return f"ffmpeg can't read this file as a video ({detail[:200]})."


def web_page_problem():
    return ("Google Drive sent a web page instead of the video. That usually means the "
            "video isn't shared as \"Anyone with the link\", or Drive's daily download "
            "limit for that file was reached. Check the sharing, or try again tomorrow, or "
            "use **Browse my computer** with Google Drive for desktop instead.")


def _looks_like_web_page(path):
    start = path.read_bytes()[:512].lstrip().lower()
    return start.startswith((b"<!doctype html", b"<html"))
