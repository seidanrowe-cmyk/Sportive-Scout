"""Showing the film in the browser: the video itself, and single still pictures.

The video is sent in pieces as the player asks for them, straight from where it is,
so a 6 GB film starts at any minute at once. Browsers can't play every kind of video;
then the page falls back to stills, which ffmpeg can make from any film.
"""
import mimetypes
import subprocess
from functools import lru_cache

from flask import Response, abort, request

from src import ffmpeg_tools

PIECE = 4 * 1024 * 1024
TYPES = {".mov": "video/quicktime", ".mkv": "video/x-matroska", ".m4v": "video/mp4"}


def send_video(path):
    """One piece of the film (HTTP range request)."""
    size = path.stat().st_size
    wanted = request.range
    span = wanted.range_for_length(size) if wanted else (0, size)
    if span is None:
        return Response(status=416, headers={"Content-Range": f"bytes */{size}"})
    start, stop = span[0], min(span[1], span[0] + PIECE)
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read(stop - start)
    kind = TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "video/mp4"
    return Response(data, 206, {"Content-Range": f"bytes {start}-{start + len(data) - 1}/{size}",
                                "Accept-Ranges": "bytes", "Content-Type": kind,
                                "Cache-Control": "no-store"})


@lru_cache(maxsize=200)
def _still(path, mtime, seconds, width):
    cmd = [ffmpeg_tools.ffmpeg_exe(), "-loglevel", "error", "-ss", f"{seconds:.2f}", "-i", path,
           "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2", "-f", "image2pipe",
           "-c:v", "mjpeg", "-q:v", "4", "-"]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=60).stdout
    except subprocess.TimeoutExpired:
        return b""


def send_still(path, seconds, width=1280):
    data = _still(str(path), path.stat().st_mtime, max(0.0, seconds), width)
    if not data:
        abort(404)
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=600"})
