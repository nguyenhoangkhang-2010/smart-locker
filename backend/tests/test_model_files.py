"""Hai mô hình khuôn mặt không nằm trong git: README phải chỉ cách tải và kèm mã băm đúng với tệp đang dùng; thiếu tệp thì báo rõ phải làm gì."""
import hashlib
import re
from pathlib import Path

import pytest

from app.services import face
from app.config import settings

ROOT = Path(__file__).resolve().parent.parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
MODELS = ("face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx")


def test_the_readme_tells_how_to_fetch_both_models_from_the_official_zoo():
    for folder, name in (("face_detection_yunet", MODELS[0]), ("face_recognition_sface", MODELS[1])):
        assert f"https://github.com/opencv/opencv_zoo/raw/main/models/{folder}/{name}" in README, name       # đúng địa chỉ tải
        assert "-OutFile models" + chr(92) + "face" + chr(92) + name in README, name                       # và lưu đúng chỗ backend tìm
    assert "requirements-ai.txt" in README and "SHA256" in README
    assert "Mô hình khuôn mặt" in README


@pytest.mark.parametrize("name", MODELS)
def test_the_hash_in_the_readme_matches_the_model_the_project_actually_uses(name):
    path = Path(settings.face_model_dir) / name
    if not path.exists():
        pytest.skip("máy này chưa tải mô hình (xem README)")
    row = re.search(rf"`{re.escape(name)}`\s*\|\s*([\d  ]+) byte\s*\|\s*`([0-9a-f]{{64}})`", README)
    assert row, f"README thiếu dòng mã băm của {name}"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == row.group(2)
    assert int(re.sub(r"\D", "", row.group(1))) == path.stat().st_size


def test_a_missing_model_says_where_to_get_it(tmp_path):
    engine = face.OpenCvEngine(model_dir=tmp_path)
    with pytest.raises(face.FaceError) as err:
        engine._load()
    assert err.value.code == "MODEL_MISSING" and "README" in err.value.message and str(tmp_path) in err.value.message
