"""代码特征（Code Features）提取器。

    la / ld                —— 直接基于 Git Diff 独立计算（不依赖数据库）
    lt                     —— 修改前相关【源代码】文件在父 Commit 中的 LOC 汇总
    complexity/methodCount —— 修改后相关源代码文件的结构指标【总和】

首个 Commit 无父提交时 lt = 0，不报错。
二进制内容（含 NUL 字节）不读取、不解析结构。
"""

from git import Commit

from app.feature import complexity_analyzer
from app.feature.feature_utils import count_loc, get_extension, is_code_file
from app.schemas.diff_schema import CommitDiffResult, CommitFileDiff
from app.schemas.feature_schema import CodeFeatures


def extract_code_features(commit: Commit, parent: Commit | None,
                          diff_result: CommitDiffResult) -> CodeFeatures:
    # la / ld：以 Git 原始 Diff 为第一依据
    la = sum(f.added_lines or 0 for f in diff_result.files)
    ld = sum(f.deleted_lines or 0 for f in diff_result.files)

    lt = 0
    complexity_total = 0
    method_total = 0

    for f in diff_result.files:
        # LT：修改前存在于父 Commit 的源代码文件
        old_path = f.old_file_path
        if old_path and is_code_file(old_path) and parent is not None:
            text = _read_blob_text(parent, old_path)
            if text is not None:
                lt += count_loc(text)

        # Complexity / MethodCount：修改后（目标 Commit）仍存在的源代码文件
        new_path = f.new_file_path
        if new_path and is_code_file(new_path):
            ext = get_extension(new_path)
            text = _read_blob_text(commit, new_path)
            if text is not None:
                cx, methods = complexity_analyzer.analyze_source(ext, text)
                complexity_total += cx
                method_total += methods

    return CodeFeatures(
        la=float(la),
        ld=float(ld),
        lt=float(lt),
        complexity=float(complexity_total),
        method_count=method_total,
    )


def _read_blob_text(commit: Commit, path: str) -> str | None:
    """安全读取某 Commit 树下文件文本；不存在或二进制返回 None。"""
    try:
        blob = commit.tree / path
    except (KeyError, TypeError, IndexError):
        return None
    stream = blob.data_stream
    try:
        data = stream.read()
    except (OSError, ValueError):
        return None
    finally:
        # GitPython 的 data_stream 直接持有 .git/objects 文件句柄，
        # 不显式关闭会在 Windows 上锁定对象文件
        close = getattr(stream, "close", None)
        if callable(close):
            close()
    # NUL 字节是判定二进制最稳妥的信号，避免 UnicodeDecodeError / 内存问题
    if b"\x00" in data:
        return None
    return data.decode("utf-8", errors="replace")
