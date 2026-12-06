"""Tài liệu và mã nguồn không được chứa ký tự điều khiển lạ. Lỗi đã gặp hai lần: dấu gạch chéo ngược trong lệnh bị dịch thành TAB hoặc
xuống trang (ví dụ "..\\tools" thành ".." + TAB + "ools"), làm lệnh trong README chạy không được mà không ai thấy."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SKIP = ("vendor", ".venv", "__pycache__", "node_modules", ".pio", "legacy", "keys", "models")
COMMAND_START = (".venv", "python ", "py -3", "cd ", "pio ", "pip ", "Invoke-WebRequest", "Copy-Item", "Get-FileHash", "$env:", "New-Item")


def text_files():
    patterns = ["README.md", "backend/README.md", "docs/*.md", "backend/app/**/*.py", "backend/app/static/index.html",
                "backend/tests/*.py", "backend/migrations/*.sql", "tools/*.py"]
    seen = []
    for pattern in patterns:
        for path in sorted(ROOT.glob(pattern)):
            if path.is_file() and not any(part in SKIP for part in path.relative_to(ROOT).parts):
                seen.append(path)
    return seen


def stray_controls(text):
    return sorted({hex(ord(c)) for c in text if ord(c) < 32 and c not in "\n\r\t"})


def commands_with_tab(text):
    return [line.strip()[:70] for line in text.splitlines() if line.lstrip().startswith(COMMAND_START) and chr(9) in line.strip()]


@pytest.mark.parametrize("path", text_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_no_stray_control_characters(path):
    text = path.read_text(encoding="utf-8")
    assert stray_controls(text) == [], f"{path.name} có ký tự điều khiển lạ (dấu gạch chéo ngược bị dịch sai?)"


@pytest.mark.parametrize("path", [p for p in text_files() if p.suffix == ".md"], ids=lambda p: str(p.relative_to(ROOT)))
def test_no_command_line_in_the_docs_contains_a_tab(path):
    assert commands_with_tab(path.read_text(encoding="utf-8")) == [], f"{path.name}: dòng lệnh có TAB (đường dẫn có dấu gạch chéo ngược bị dịch?)"


def test_the_checks_themselves_catch_the_two_bugs_seen_before():
    assert stray_controls("models" + chr(12) + "ace") == ["0xc"]                                     # xuống trang thay cho dấu gạch chéo ngược + f
    broken = ".venv" + chr(92) + "Scripts" + chr(92) + "python.exe .." + chr(9) + "ools" + chr(92) + "x.py"
    assert commands_with_tab(broken) == [broken[:70]]                                                  # TAB thay cho dấu gạch chéo ngược + t
    assert stray_controls("bình thường\ttab\nvà xuống dòng") == [] and commands_with_tab("không phải lệnh\tcó tab") == []


def test_there_is_something_to_scan():
    names = {p.name for p in text_files()}
    assert {"README.md", "HUONG_DAN_DEMO.md", "index.html", "ops.py"} <= names
