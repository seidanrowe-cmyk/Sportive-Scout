"""Finding game videos already on the computer, and reading a pasted location."""
import os
import time
from pathlib import Path

import pytest

from src import local_videos, video_check


def make_file(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)          # sparse: the right size without using the disk
    return path


BIG = local_videos.SMALLEST_GAME_BYTES + 1


def test_finds_game_videos_newest_first(tmp_path):
    old = make_file(tmp_path / "Downloads" / "old game.mp4", BIG)
    new = make_file(tmp_path / "Downloads" / "season" / "new game.MOV", BIG)
    os.utime(old, (time.time() - 86400, time.time() - 86400))
    make_file(tmp_path / "Downloads" / "notes.txt", BIG)              # not a video
    make_file(tmp_path / "Downloads" / "tiny clip.mp4", 1000)          # too small for a game
    make_file(tmp_path / "Downloads" / ".hidden" / "x.mp4", BIG)       # hidden folder
    found = local_videos.find_videos([tmp_path / "Downloads"])
    assert [v.path for v in found] == [new, old]
    assert "new game.MOV" in found[0].label(home=tmp_path)
    assert "Downloads/season" in found[0].label(home=tmp_path).replace("\\", "/")


def test_depth_limit_and_no_duplicates(tmp_path):
    deep = make_file(tmp_path / "a" / "b" / "c" / "d" / "e" / "game.mp4", BIG)
    shallow = make_file(tmp_path / "a" / "game.mp4", BIG)
    found = local_videos.find_videos([tmp_path / "a", tmp_path / "a"], max_depth=2)
    assert [v.path for v in found] == [shallow]
    assert deep not in [v.path for v in found]


def test_missing_and_unreadable_folders_are_skipped(tmp_path):
    assert local_videos.find_videos([tmp_path / "nope"]) == []


def test_places_include_common_folders_and_google_drive(tmp_path):
    for name in ("Downloads", "Desktop"):
        (tmp_path / name).mkdir()
    drive = tmp_path / "Library" / "CloudStorage" / "GoogleDrive-coach@x.com" / "My Drive"
    drive.mkdir(parents=True)
    places = local_videos.places_to_look(home=tmp_path)
    assert tmp_path / "Downloads" in places and tmp_path / "Desktop" in places
    assert drive in places
    assert tmp_path / "Movies" not in places                 # not on this computer


@pytest.mark.parametrize("pasted, expected", [
    ('"C:\\Users\\coach\\Downloads\\game.mp4"', "C:\\Users\\coach\\Downloads\\game.mp4"),
    ("  /Users/coach/Downloads/game.mp4 \n", "/Users/coach/Downloads/game.mp4"),
    ("'/Users/coach/My Drive/game.mp4'", "/Users/coach/My Drive/game.mp4"),
    ("file:///Users/coach/Downloads/U-High%20vs%20GW.mp4", "/Users/coach/Downloads/U-High vs GW.mp4"),
])
def test_clean_pasted_path(pasted, expected):
    assert str(local_videos.clean_pasted_path(pasted)) == str(Path(expected))


def test_terminal_style_escaped_spaces():
    if os.sep != "/":
        pytest.skip("Mac and Linux only")
    cleaned = local_videos.clean_pasted_path("/Users/coach/U-High\\ vs\\ GW.mp4")
    assert str(cleaned) == "/Users/coach/U-High vs GW.mp4"


def test_home_folder_and_empty():
    assert local_videos.clean_pasted_path("~/game.mp4") == Path.home() / "game.mp4"
    assert local_videos.clean_pasted_path("   ") is None


def test_pasted_path_problems(tmp_path):
    video = make_file(tmp_path / "game.mp4", 10)
    assert local_videos.pasted_path_problem(video) is None
    assert "no file" in local_videos.pasted_path_problem(tmp_path / "missing.mp4")
    assert "folder" in local_videos.pasted_path_problem(tmp_path)
    text = make_file(tmp_path / "game.txt", 10)
    assert "not a video" in local_videos.pasted_path_problem(text)


def test_in_google_drive():
    assert local_videos.in_google_drive(
        Path("/Users/c/Library/CloudStorage/GoogleDrive-c@x.com/My Drive/g.mp4"))
    assert not local_videos.in_google_drive(Path("/Users/c/Downloads/g.mp4"))


def test_check_gives_length_for_a_real_video(tmp_path):
    from src import ffmpeg_tools
    import subprocess
    video = tmp_path / "clip.mp4"
    subprocess.run([ffmpeg_tools.ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=640x480:rate=25:duration=12", "-pix_fmt", "yuv420p",
                    "-b:v", "1M",
                    str(video)], check=True)
    problem, seconds = video_check.check(video)
    assert problem is None and 11.5 < seconds < 12.5
    assert video_check.check(tmp_path)[0] == "That's a folder, not a video file."
    assert video.stat().st_size > video_check.MIN_VIDEO_BYTES
    broken = tmp_path / "broken.mp4"                 # garbage with a video name
    broken.write_bytes(os.urandom(300 * 1024))
    problem, seconds = video_check.check(broken)
    assert problem and seconds is None
