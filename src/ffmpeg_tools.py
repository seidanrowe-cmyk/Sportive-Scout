"""Finds ffmpeg, the free program that reads video, so the coach never installs it.

If ffmpeg is already on the computer it is used. Otherwise the copy that comes
with the `imageio-ffmpeg` Python package is used (pip installs it with the
rest of requirements.txt), on Mac, Windows, Linux and Streamlit Cloud alike.
The video length is read with ffmpeg itself, so ffprobe is not needed either.
"""
import re
import shutil
import subprocess
from functools import lru_cache


class FFmpegMissing(RuntimeError):
    """No ffmpeg anywhere; the message says how to fix it."""


@lru_cache(maxsize=1)
def ffmpeg_exe():
    """Path to an ffmpeg program: the computer's own, else the bundled one."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as error:               # package missing or no binary for this computer
        raise FFmpegMissing(
            "The app can't find ffmpeg, the program it uses to read video. In the "
            "terminal, in the Sportive-Scout folder, run "
            "`pip install -r requirements.txt`, then restart the app.") from error


def probe(path):
    """(length in seconds or None, ffmpeg's messages) for a video file.

    Asking ffmpeg to open a file with no output prints the file's details,
    including "Duration: 01:32:10.12", without converting anything.
    """
    result = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                            capture_output=True, text=True, errors="replace")
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if not match:
        return None, result.stderr
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds), result.stderr
