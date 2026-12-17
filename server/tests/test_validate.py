"""上传安全校验测试（SECURITY.md §7）：魔数、白名单、大小、压缩炸弹、路径穿越。"""

from __future__ import annotations

import zipfile

import pytest

from server.app.core.errors import ApiError
from server.app.core.paths import PathTraversalError, kb_file_path, tmp_path
from server.app.services.ingestion.validate import (
    check_image_pixels,
    check_text_content,
    check_zip_bomb,
    sanitize_filename,
    validate_upload,
)


def _raises_code(func, code):
    with pytest.raises(ApiError) as exc_info:
        func()
    assert exc_info.value.code == code, exc_info.value.code


PDF_HEAD = b"%PDF-1.4\nfake"
PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG_HEAD = b"\xff\xd8\xff\xe0" + b"\x00" * 16
ZIP_HEAD = b"PK\x03\x04" + b"\x00" * 16


def test_extension_whitelist():
    _raises_code(lambda: validate_upload("evil.exe", b"MZ\x90\x00", 100), "41501")
    _raises_code(lambda: validate_upload("noext", b"abc", 100), "41501")


def test_magic_mismatch():
    _raises_code(lambda: validate_upload("fake.pdf", b"MZ\x90\x00\x03", 100), "41501")
    _raises_code(lambda: validate_upload("fake.png", b"GIF89a", 100), "41501")
    _raises_code(lambda: validate_upload("fake.jpg", b"BM", 100), "41501")


def test_magic_match_ok():
    assert validate_upload("a.pdf", PDF_HEAD, 100).kind == "pdf"
    assert validate_upload("a.png", PNG_HEAD, 100).kind == "image"
    assert validate_upload("a.jpg", JPEG_HEAD, 100).kind == "image"
    assert validate_upload("a.docx", ZIP_HEAD, 100).kind == "docx"
    assert validate_upload("a.txt", "你好".encode(), 6).kind == "txt"
    assert validate_upload("a.md", b"# title", 7).kind == "md"
    assert validate_upload("a.csv", b"a,b", 3).kind == "csv"


def test_size_limit():

    from server.app.core.config import get_settings

    big = get_settings().max_upload_mb * 1024 * 1024 + 1
    _raises_code(lambda: validate_upload("a.pdf", PDF_HEAD, big), "41301")


def test_empty_file():
    _raises_code(lambda: validate_upload("a.pdf", PDF_HEAD, 0), "41501")


def test_text_nul_rejected():
    _raises_code(lambda: check_text_content(b"abc\x00def"), "41501")


def test_text_not_utf8_rejected():
    _raises_code(lambda: check_text_content(b"\xff\xfe\xfa\xfb"), "41501")


def test_text_utf8_bom_ok():
    check_text_content("中文".encode())
    check_text_content("\ufeff中文".encode("utf-8-sig"))


def _make_ooxml(path, main_part: str, inflated: int = 100):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(f"{main_part}document.xml", "x" * inflated)


def test_zip_bomb_missing_content_types(tmp_path):
    path = tmp_path / "fake.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", "x")
    _raises_code(lambda: check_zip_bomb(path, "docx"), "41501")


def test_zip_bomb_missing_main_part(tmp_path):
    path = tmp_path / "fake.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("other/x.txt", "x")
    _raises_code(lambda: check_zip_bomb(path, "docx"), "41501")


def test_zip_bomb_ratio(tmp_path):
    path = tmp_path / "bomb.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "0" * 5_000_000)
    _raises_code(lambda: check_zip_bomb(path, "docx"), "42202")


def test_zip_ok(tmp_path):
    path = tmp_path / "ok.docx"
    _make_ooxml(path, "word/", inflated=1000)
    check_zip_bomb(path, "docx")  # 不抛异常


def test_image_pixels():
    check_image_pixels(1000, 1000)
    _raises_code(lambda: check_image_pixels(20000, 20000), "42202")
    _raises_code(lambda: check_image_pixels(0, 0), "42201")


def test_sanitize_filename():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("a\x00b\\c/d.pdf") == "d.pdf"  # 只取文件名部分并清洗控制字符
    assert sanitize_filename("C:\\Users\\doc.pdf") == "doc.pdf"
    assert len(sanitize_filename("长" * 400 + ".pdf")) <= 255


# --------------------------------------------------------------------------- #
# 路径穿越（SECURITY.md §8）
# --------------------------------------------------------------------------- #

def test_kb_file_path_accepts_only_uuid_format():
    kb_file_path(1, "0123456789abcdef0123456789abcdef.pdf")  # 正常
    with pytest.raises(PathTraversalError):
        kb_file_path(1, "../../etc/passwd")
    with pytest.raises(PathTraversalError):
        kb_file_path(1, "..\\..\\windows\\system32")
    with pytest.raises(PathTraversalError):
        kb_file_path(1, "a" * 300 + ".pdf")
    with pytest.raises(PathTraversalError):
        kb_file_path(1, "0123456789abcdef0123456789abcdef.pdf%00.exe")


def test_kb_file_path_stays_within_data_dir(tmp_path, monkeypatch):

    from server.app.core.config import reset_settings_cache

    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path / "data"))
    reset_settings_cache()
    try:
        path = kb_file_path(1, "0123456789abcdef0123456789abcdef.pdf")
        assert str(path.resolve()).startswith(str((tmp_path / "data" / "kbs").resolve()))
    finally:
        reset_settings_cache()


def test_tmp_path_rules():
    assert tmp_path(".tmp-abc123").name == ".tmp-abc123"
    with pytest.raises(PathTraversalError):
        tmp_path("../../etc")
    with pytest.raises(PathTraversalError):
        tmp_path("a/b")
    with pytest.raises(PathTraversalError):
        tmp_path("")


def test_kb_id_must_be_int():
    with pytest.raises(ValueError):
        kb_file_path("1; DROP TABLE users", "0123456789abcdef0123456789abcdef.pdf")
