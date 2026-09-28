"""SZZ 行级噪声过滤：空白行 / 纯空白格式变化 / 注释行识别。

- normalize_ws：删除全部空白字符后比较。旧行与同 hunk 新行 normalize 相等，
  说明只是缩进 / 空格 / 换行差异（whitespace-only），不是缺陷修复证据；
- is_comment_line：按扩展名的注释风格保守判定，注释行仍保留证据但降置信度；
- 行类型：CODE / COMMENT / BLANK / WHITESPACE_ONLY。
"""

from app.szz.file_rules import split_extension
from app.szz.szz_config import COMMENT_STYLES_BY_EXT

LINE_CODE = "CODE"
LINE_COMMENT = "COMMENT"
LINE_BLANK = "BLANK"
LINE_WS_ONLY = "WHITESPACE_ONLY"


def normalize_ws(content: str) -> str:
    """去除全部空白字符（空格/制表/换行/CR），用于格式噪声比较。"""
    return "".join((content or "").split())


def is_comment_line(content: str, file_path: str) -> bool:
    """保守判定一行是否是纯注释（去掉空白后）。

    支持 // 、/* ... */、* 块注释续行、# 、-- 、<!-- -->。
    行尾注释（code; // xxx）不计为纯注释，仍按代码处理（缺陷可能就在代码里）。
    """
    stripped = (content or "").strip()
    if not stripped:
        return False

    styles = COMMENT_STYLES_BY_EXT.get(split_extension(file_path))
    if styles is None:
        # 未知语言：无法判定，按代码处理（不丢证据）
        return False

    if "slash" in styles and stripped.startswith("//"):
        return True
    if "hash" in styles and stripped.startswith("#"):
        return True
    if "dash" in styles and stripped.startswith("--"):
        return True
    if "block" in styles and (
        stripped.startswith("/*") or stripped.endswith("*/")
    ):
        return True
    # javadoc / block 续行：" * ..."（必须带星号前缀，避免误伤乘法表达式）
    if "star" in styles and stripped.startswith("*"):
        return True
    if "xml" in styles and (
        stripped.startswith("<!--") or stripped.endswith("-->")
        or stripped.startswith("<?") and stripped.endswith("?>")
    ):
        return True
    return False


def classify_deleted_line(content: str, file_path: str,
                          whitespace_only: bool = False) -> str:
    """对 Fix Diff 中一条删除行（已去掉前导 '-'）分类。"""
    if not (content or "").strip():
        return LINE_BLANK
    if whitespace_only:
        return LINE_WS_ONLY
    if is_comment_line(content, file_path):
        return LINE_COMMENT
    return LINE_CODE
