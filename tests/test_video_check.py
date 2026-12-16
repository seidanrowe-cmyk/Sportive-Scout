"""Tests for the plain-words video check (broken downloads, web pages, missing ffmpeg)."""
import subprocess
import sys
import types

import pytest

from src import drive_link, extract, ffmpeg_tools, video_check



@pytest.fixture(scope="module")
def good_video(tmp_path_factory):
    path = tmp_path_factory.mktemp("v") / "game.mp4"
    subprocess.run([ffmpeg_tools.ffmpeg_exe(), "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc=s=640x360:d=60", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_web_page_saved_as_mp4_is_explained(tmp_path):
    page = tmp_path / "game.mp4"
    page.write_text("<!DOCTYPE html><html><title>Google Drive - Quota exceeded</title></html>")
    assert "web page" in video_check.video_problem(page)


def test_nearly_empty_file_is_explained(tmp_path):
    tiny = tmp_path / "game.mp4"
    tiny.write_bytes(b"\x00" * 100)
    assert "stopped early" in video_check.video_problem(tiny)


def test_missing_ffmpeg_gives_install_advice(tmp_path, monkeypatch):
    big = tmp_path / "game.mp4"
    big.write_bytes(b"\x00" * video_check.MIN_VIDEO_BYTES)
    def missing():
        raise ffmpeg_tools.FFmpegMissing("The app can't find ffmpeg")
    monkeypatch.setattr(ffmpeg_tools, "ffmpeg_exe", missing)
    assert "can't find ffmpeg" in video_check.video_problem(big)


def test_good_video_passes(good_video):
    assert video_check.video_problem(good_video) is None


def test_cut_off_download_is_explained(good_video, tmp_path):
    cut = tmp_path / "cut.mp4"
    data = good_video.read_bytes()
    assert len(data) // 2 >= video_check.MIN_VIDEO_BYTES
    cut.write_bytes(data[: len(data) // 2])      # the index at the end never arrived
    assert "incomplete" in video_check.video_problem(cut)


def test_drive_download_deletes_a_broken_file(tmp_path, monkeypatch):
    def download(**kwargs):
        (tmp_path / "game.mp4").write_text("<!DOCTYPE html><html>virus scan warning</html>")
        return str(tmp_path / "game.mp4")
    monkeypatch.setitem(sys.modules, "gdown", types.SimpleNamespace(download=download))
    monkeypatch.setattr(video_check, "missing_ffmpeg", lambda: None)
    with pytest.raises(drive_link.DriveError, match="web page"):
        drive_link.download_video("abc", film_dir=tmp_path)
    assert not (tmp_path / "game.mp4").exists()


def test_bundled_ffmpeg_is_used_when_the_computer_has_none(good_video, monkeypatch):
    """The coach's computer has no ffmpeg (like the error 'No such file: ffprobe')."""
    monkeypatch.setattr(ffmpeg_tools.shutil, "which", lambda name: None)
    ffmpeg_tools.ffmpeg_exe.cache_clear()
    try:
        assert "imageio_ffmpeg" in ffmpeg_tools.ffmpeg_exe()
        assert extract.video_duration(good_video) == pytest.approx(60, abs=0.5)
        assert video_check.video_problem(good_video) is None
    finally:
        ffmpeg_tools.ffmpeg_exe.cache_clear()
