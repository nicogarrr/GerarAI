from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from app.services import document_ingestion_service as ingestion


@pytest.fixture
def image(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _: "/test/tesseract")
    content = BytesIO()
    Image.new("RGB", (64, 64)).save(content, format="PNG")
    return content.getvalue()


def test_simultaneous_ocr_does_not_start_another_process(monkeypatch, image):
    monkeypatch.setattr(ingestion, "get_settings", lambda: SimpleNamespace(is_production=False))
    calls = []

    def run(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            with pytest.raises(ValueError, match="OCR ocupado"):
                ingestion.DocumentIngestionService()._parse_image_ocr(image, ".png")
        return SimpleNamespace(stdout=b"Sufficient OCR text for test fixture", returncode=0)

    monkeypatch.setattr("subprocess.run", run)
    result = ingestion.DocumentIngestionService()._parse_image_ocr(image, ".png")
    assert result.parser == "image_ocr"
    assert len(calls) == 1
    assert calls[0]["env"]["OMP_THREAD_LIMIT"] == "1"
    assert calls[0]["timeout"] == 120


def test_ocr_does_not_start_when_shared_lock_is_unavailable(monkeypatch, image):
    monkeypatch.setattr(ingestion, "get_settings", lambda: SimpleNamespace(is_production=True))
    monkeypatch.setattr(ingestion, "redis_client_with_backoff", lambda *a, **k: None, raising=False)
    calls = []

    def run(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(stdout=b"Sufficient OCR text for test fixture", returncode=0)

    monkeypatch.setattr("subprocess.run", run)
    with pytest.raises(ValueError, match="OCR no disponible temporalmente"):
        ingestion.DocumentIngestionService()._parse_image_ocr(image, ".png")
    assert calls == []


def test_shared_lock_released_after_process_timeout(monkeypatch, image):
    import subprocess

    calls = []

    class Lock:
        def acquire(self, *, blocking):
            calls.append(("acquire", blocking))
            return True

        def release(self):
            calls.append(("release",))

    def lock(_key, *, timeout):
        calls.append(("ttl", timeout))
        return Lock()

    def run(*_args, **kwargs):
        raise subprocess.TimeoutExpired("tesseract", kwargs["timeout"])

    monkeypatch.setattr(ingestion, "get_settings", lambda: SimpleNamespace(is_production=True))
    monkeypatch.setattr(ingestion, "redis_client_with_backoff",
                        lambda *a, **k: SimpleNamespace(lock=lock), raising=False)
    monkeypatch.setattr("subprocess.run", run)
    with pytest.raises(ValueError, match="tardo demasiado"):
        ingestion.DocumentIngestionService()._parse_image_ocr(image, ".png")
    assert calls == [("ttl", 150), ("acquire", False), ("release",)]
