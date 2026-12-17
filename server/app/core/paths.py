"""磁盘路径唯一入口：全部读写路径必须经本模块拼接并做前缀校验（SECURITY.md §8）。"""

from __future__ import annotations

import re
from pathlib import Path

from .config import get_settings

# 服务端生成的文件名：32 位 hex + 白名单扩展名
_STORED_NAME_RE = re.compile(r"^[0-9a-f]{32}\.[a-z0-9]{1,8}$")
# 临时名：允许字母/数字/点/下划线/连字符（如 .tmp-<uuid>、up-<uuid>.<ext>）
_TMP_NAME_RE = re.compile(r"^[0-9a-zA-Z.][0-9a-zA-Z._-]{0,63}$")


class PathTraversalError(RuntimeError):
    """路径越界（拼接结果逃出 data/kbs 或 data/tmp）。"""


def _ensure_within(path: Path, base: Path) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(base.resolve())
    except ValueError as exc:
        raise PathTraversalError("路径越界") from exc
    return resolved


def kb_dir(kb_id: int) -> Path:
    """data/kbs/<kb_id>/（kb_id 必须为整数）。"""
    base = get_settings().kbs_dir
    return _ensure_within(base / str(int(kb_id)), base)


def kb_files_dir(kb_id: int) -> Path:
    return kb_dir(kb_id) / "files"


def kb_file_path(kb_id: int, stored_name: str) -> Path:
    """data/kbs/<id>/files/<uuid.ext>；stored_name 只接受服务端生成格式。"""
    if not _STORED_NAME_RE.match(stored_name):
        raise PathTraversalError("文件名格式非法")
    base = kb_files_dir(kb_id)
    return _ensure_within(base / stored_name, base)


def kb_index_dir(kb_id: int) -> Path:
    return kb_dir(kb_id) / "index"


def kb_dense_dir(kb_id: int) -> Path:
    return kb_dir(kb_id) / "dense"


def tmp_path(name: str) -> Path:
    """data/tmp/<name>；name 只接受安全字符（索引构建 .tmp-<uuid>/ 与上传暂存）。"""
    if not _TMP_NAME_RE.match(name):
        raise PathTraversalError("临时文件名非法")
    base = get_settings().tmp_dir
    return _ensure_within(base / name, base)
