"""The model download keeps only a file whose fingerprint matches (no network)."""
import pytest

from src import detector

GOOD = b"x" * 64


@pytest.fixture
def model_dir(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(detector, "MODEL_PATH", tmp_path / "models" / "yolox_s.onnx")
    monkeypatch.setattr(detector, "MODEL_MIN_BYTES", 10)
    monkeypatch.setattr(detector, "MODEL_SHA256", hashlib.sha256(GOOD).hexdigest())
    monkeypatch.setattr(detector.time, "sleep", lambda s: None)
    return tmp_path


def fake_downloads(monkeypatch, payloads):
    queue = list(payloads)

    def download(partial, progress):
        data = queue.pop(0)
        if isinstance(data, Exception):
            raise data
        partial.write_bytes(data)
    monkeypatch.setattr(detector, "_download", download)
    return queue


def test_damaged_download_is_retried(model_dir, monkeypatch):
    left = fake_downloads(monkeypatch, [b"y" * 64, OSError("timed out"), GOOD])
    path = detector.ensure_model()
    assert path.read_bytes() == GOOD and not left


def test_gives_up_with_a_plain_message(model_dir, monkeypatch):
    fake_downloads(monkeypatch, [b"bad" * 20] * detector.DOWNLOAD_TRIES)
    with pytest.raises(detector.DetectorUnavailable, match="internet connection"):
        detector.ensure_model()
    assert not detector.MODEL_PATH.exists()


def test_damaged_saved_copy_is_replaced(model_dir, monkeypatch):
    detector.MODEL_PATH.parent.mkdir()
    detector.MODEL_PATH.write_bytes(b"z" * 64)
    fake_downloads(monkeypatch, [GOOD])
    assert detector.ensure_model().read_bytes() == GOOD


def test_good_saved_copy_is_not_downloaded_again(model_dir, monkeypatch):
    detector.MODEL_PATH.parent.mkdir()
    detector.MODEL_PATH.write_bytes(GOOD)
    fake_downloads(monkeypatch, [])
    assert detector.ensure_model().read_bytes() == GOOD
