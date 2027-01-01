"""Tests for the two easy ways to bring in film: Browse and a Google Drive link."""
import subprocess
import shutil
import sys
import types
from collections import namedtuple

import pytest

from src import drive_link, file_picker


# ---------- Google Drive links ----------

@pytest.mark.parametrize("link, expected", [
    ("https://drive.google.com/file/d/1AbC-xyz_9/view?usp=sharing", ("file", "1AbC-xyz_9")),
    ("https://drive.google.com/file/u/0/d/1AbC/view", ("file", "1AbC")),
    ("https://drive.google.com/open?id=1AbC", ("file", "1AbC")),
    ("  https://drive.google.com/drive/folders/1Fold_er-9?usp=drive_link ", ("folder", "1Fold_er-9")),
    ("https://drive.google.com/drive/u/0/folders/1Fold", ("folder", "1Fold")),
    ("https://youtube.com/watch?v=abc", None),
    ("", None),
])
def test_parse_link(link, expected):
    assert drive_link.parse_link(link) == expected


def fake_gdown(monkeypatch, download=None, download_folder=None):
    module = types.SimpleNamespace(download=download, download_folder=download_folder)
    monkeypatch.setitem(sys.modules, "gdown", module)
    monkeypatch.setattr(drive_link, "drive_name", lambda file_id: None)     # no internet in tests


def test_download_video_saves_into_film_folder_and_reports_progress(tmp_path, monkeypatch):
    seen = []

    def download(id, output, quiet, resume, progress):
        assert output == str(tmp_path) + "/" and resume
        progress(5, 10)
        (tmp_path / "Lions vs Eagles.mp4").write_bytes(b"x")
        return str(tmp_path / "Lions vs Eagles.mp4")
    fake_gdown(monkeypatch, download=download)
    monkeypatch.setattr(drive_link.video_check, "video_problem", lambda path: None)
    name = drive_link.download_video("abc", film_dir=tmp_path, progress=lambda d, t: seen.append((d, t)))
    assert name == "Lions vs Eagles.mp4" and seen == [(5, 10)]


def test_download_video_explains_a_video_that_is_not_shared(tmp_path, monkeypatch):
    def download(**kwargs):
        raise RuntimeError("Cannot retrieve the public link of the file. You may need to "
                           "change the permission to 'Anyone with the link'")
    fake_gdown(monkeypatch, download=download)
    with pytest.raises(drive_link.DriveError, match="Anyone with the link"):
        drive_link.download_video("abc", film_dir=tmp_path)


def test_download_video_explains_no_internet(tmp_path, monkeypatch):
    def download(**kwargs):
        raise OSError("HTTPSConnectionPool(host='drive.google.com'): Max retries exceeded")
    fake_gdown(monkeypatch, download=download)
    with pytest.raises(drive_link.DriveError, match="internet"):
        drive_link.download_video("abc", film_dir=tmp_path)


def test_download_video_refuses_a_link_that_is_not_a_video(tmp_path, monkeypatch):
    fake_gdown(monkeypatch, download=lambda **k: str(tmp_path / "roster.pdf"))
    with pytest.raises(drive_link.DriveError, match="isn't a video"):
        drive_link.download_video("abc", film_dir=tmp_path)


def test_big_film_keeps_its_drive_name(tmp_path, monkeypatch):
    def download(id, output, quiet, resume, progress):
        (tmp_path / "x").write_bytes(b"film")
        assert output == str(tmp_path / "Lions vs. Tigers.mp4")
        return str(shutil.move(tmp_path / "x", output))
    fake_gdown(monkeypatch, download=download)
    monkeypatch.setattr(drive_link, "drive_name", lambda file_id: "Lions vs. Tigers.mp4")
    monkeypatch.setattr(drive_link.video_check, "video_problem", lambda path: None)
    assert drive_link.download_video("abc", film_dir=tmp_path) == "Lions vs. Tigers.mp4"


def test_big_film_with_a_made_up_name_is_kept_when_it_plays(tmp_path, monkeypatch):
    odd = tmp_path / "download?id=abcdefgh"
    odd.write_bytes(b"film")
    fake_gdown(monkeypatch, download=lambda **k: str(odd))
    monkeypatch.setattr(drive_link.video_check, "video_problem", lambda path: None)
    assert drive_link.download_video("abcdefgh", film_dir=tmp_path) == "Drive film abcdef.mp4"
    assert not odd.exists()


def test_list_folder_videos_keeps_only_videos(monkeypatch):
    File = namedtuple("File", "id path local_path")
    files = [File("2", "game2.MOV", ""), File("1", "season/game1.mp4", ""),
             File("3", "roster.pdf", "")]
    fake_gdown(monkeypatch, download_folder=lambda **k: files)
    assert drive_link.list_folder_videos("f") == [
        {"id": "2", "name": "game2.MOV"}, {"id": "1", "name": "season/game1.mp4"}]


# ---------- Browse button ----------

def fake_run(monkeypatch, returncode, stdout="", stderr=""):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)
    monkeypatch.setattr(file_picker.subprocess, "run", run)


def test_pick_video_returns_the_chosen_path(monkeypatch):
    fake_run(monkeypatch, 0, stdout="/Users/coach/My Drive/game.mp4\n")
    assert str(file_picker.pick_video()) == "/Users/coach/My Drive/game.mp4"


def test_pick_video_returns_none_when_window_is_closed(monkeypatch):
    fake_run(monkeypatch, 0, stdout="\n")
    assert file_picker.pick_video() is None


def test_pick_video_explains_when_no_window_can_open(monkeypatch):
    fake_run(monkeypatch, 1, stderr="_tkinter.TclError: no display name")
    with pytest.raises(file_picker.PickerUnavailable, match="Codespace"):
        file_picker.pick_video()
    fake_run(monkeypatch, 1, stderr="ModuleNotFoundError: No module named 'tkinter'")
    with pytest.raises(file_picker.PickerUnavailable, match="tkinter"):
        file_picker.pick_video()


def gdown_message(reason):
    """The way gdown 6 wraps the reason Google gave."""
    return ("Failed to retrieve file url:\n\n\t" + reason.replace(". ", ".\n\t") +
            "\n\nYou may still be able to access the file from the browser:\n\n\t"
            "https://drive.google.com/uc?id=abc\n\nbut Gdown can't. Please check "
            "connections and permissions.")


def test_download_video_explains_drive_limiting_a_big_video(tmp_path, monkeypatch):
    def download(**kwargs):
        raise RuntimeError(gdown_message(
            "Too many users have viewed or downloaded this file recently. Please try "
            "accessing the file again later."))
    fake_gdown(monkeypatch, download=download)
    with pytest.raises(drive_link.DriveError, match="from the list") as caught:
        drive_link.download_video("abc", film_dir=tmp_path)
    assert "limiting downloads" in str(caught.value)


def test_download_video_passes_on_googles_own_reason(tmp_path, monkeypatch):
    def download(**kwargs):
        raise RuntimeError(gdown_message("Something new went wrong."))
    fake_gdown(monkeypatch, download=download)
    with pytest.raises(drive_link.DriveError) as caught:
        drive_link.download_video("abc", film_dir=tmp_path)
    message = str(caught.value)
    assert "Something new went wrong." in message and "pick the downloaded file" in message
    assert "Failed to retrieve file url" not in message


def test_wrapped_not_shared_message_still_explains_sharing(tmp_path, monkeypatch):
    def download(**kwargs):
        raise RuntimeError(gdown_message("Cannot retrieve the public link of the file."))
    fake_gdown(monkeypatch, download=download)
    with pytest.raises(drive_link.DriveError, match="Anyone with the link"):
        drive_link.download_video("abc", film_dir=tmp_path)
