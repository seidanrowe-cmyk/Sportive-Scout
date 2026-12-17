"""Checks that a video file can actually be read, and says why not in plain words.

A file can be named game.mp4 and still not be a video: a download that
stopped halfway, a web page Google Drive sent instead of the video, or a
computer without ffmpeg (the free program that reads video). Each of those
gets its own advice here, instead of a confusing error later.
"""
from pathlib import Path

from src import ffmpeg_tools

MIN_VIDEO_BYTES = 100 * 1024          # anything smaller can't be a game film


def missing_ffmpeg():
    """How to fix it if no ffmpeg can be found (not even the bundled one), else None."""
    try:
        ffmpeg_tools.ffmpeg_exe()
    except ffmpeg_tools.FFmpegMissing as problem:
        return str(problem)
    return None


def video_problem(path):
    """Why `path` can't be read as a video, in plain words, or None if it's fine."""
    return check(path)[0]


def check(path):
    """(problem in plain words or None, length in seconds or None) for a video file."""
    problem, seconds = _check(Path(path))
    return problem, (None if problem else seconds)


def _check(path):
    if not path.exists():
        return f"The video isn't there: {path}", None
    if path.is_dir():
        return "That's a folder, not a video file.", None
    size = path.stat().st_size
    if size < MIN_VIDEO_BYTES and _looks_like_web_page(path):
        return web_page_problem(), None
    if size < MIN_VIDEO_BYTES:
        return ("The video file is almost empty, so the download probably stopped early. "
                "Get the video again."), None
    if (problem := missing_ffmpeg()):
        return problem, None
    seconds, messages = ffmpeg_tools.probe(path)
    if seconds:
        return None, seconds
    if "moov atom not found" in messages:
        return ("The video file is incomplete (the download stopped early, or it was "
                "still uploading to Google Drive). Get the video again. "
                f"Size so far: {size / 1024 ** 3:.1f} GB."), None
    if "Permission denied" in messages or "Operation not permitted" in messages:
        return ("Your computer won't let the app open that file. On a Mac: System "
                "Settings → Privacy & Security → Files and Folders (or Full Disk Access), "
                "turn on Terminal, then restart the app. Or move the video to your "
                "Desktop or Downloads folder."), None
    detail = (messages.strip().splitlines() or ["no details"])[-1]
    return f"ffmpeg can't read this file as a video ({detail[:200]}).", None


def web_page_problem():
    return ("Google Drive sent a web page instead of the video. That usually means the "
            "video isn't shared as \"Anyone with the link\", or Drive's daily download "
            "limit for that file was reached. Check the sharing, or try again tomorrow, or "
            "download the video in your browser and use **Pick it from this computer** instead.")


def _looks_like_web_page(path):
    start = path.read_bytes()[:512].lstrip().lower()
    return start.startswith((b"<!doctype html", b"<html"))
