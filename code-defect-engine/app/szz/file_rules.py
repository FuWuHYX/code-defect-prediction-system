"""SZZ 文件过滤：只保留文本源码，排除二进制 / lock / vendor / 生成文件。

判定全部基于路径字符串（posix 风格，Git 输出即此风格），不读文件内容；
Git 自身的 "Binary files differ" 判定优先级最高，由调用方先做。
"""

import posixpath
from dataclasses import dataclass
from typing import Optional

from app.szz.szz_config import (
    ALLOWED_SOURCE_BASENAMES,
    ALLOWED_SOURCE_EXTENSIONS,
    BINARY_EXTENSIONS,
    EXCLUDED_BASENAMES,
    EXCLUDED_PATH_PARTS,
    GENERATED_FILE_MARKERS,
)


@dataclass
class FileDecision:
    analyze: bool
    reason: Optional[str] = None  # 排除原因代码；analyze=True 时为 None


def split_extension(path: str) -> str:
    """取小写扩展名（不含点）；无扩展名返回空串。"""
    name = posixpath.basename(path or "")
    ext = posixpath.splitext(name)[1]
    return ext[1:].lower() if ext.startswith(".") else ""


def classify_source_file(path: str, is_binary: bool = False) -> FileDecision:
    """判定文件是否参与 SZZ 行级分析。

    返回 analyze=False 时 reason 为：
    BINARY_FILE / LOCK_FILE / VENDOR_PATH / GENERATED_FILE / NOT_SOURCE
    """
    if not path:
        return FileDecision(False, "NOT_SOURCE")

    name = posixpath.basename(path).lower()
    ext = split_extension(path)
    parts = [p.lower() for p in path.split("/") if p and p != "."]

    if is_binary:
        return FileDecision(False, "BINARY_FILE")
    if name in EXCLUDED_BASENAMES:
        return FileDecision(False, "LOCK_FILE")
    if any(part in EXCLUDED_PATH_PARTS for part in parts[:-1]):
        return FileDecision(False, "VENDOR_PATH")
    if any(marker in name for marker in GENERATED_FILE_MARKERS):
        return FileDecision(False, "GENERATED_FILE")
    if ext in BINARY_EXTENSIONS:
        return FileDecision(False, "BINARY_FILE")
    if name in ALLOWED_SOURCE_BASENAMES:
        return FileDecision(True)
    if ext in ALLOWED_SOURCE_EXTENSIONS:
        return FileDecision(True)
    return FileDecision(False, "NOT_SOURCE")
