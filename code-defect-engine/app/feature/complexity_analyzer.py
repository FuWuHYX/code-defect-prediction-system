"""轻量级代码结构分析：圈复杂度近似 + 方法/函数数量。

设计目标（本阶段）：稳定、可解释、可测试，不追求编译器级 AST 精度。
支持语言：Java / Python / JavaScript / TypeScript（及 C/C++/C#/Go 粗粒度）。
非源代码（.md/.json/.xml/图片/jar/class 等）与二进制内容一律跳过。

圈复杂度近似统一口径：
    Complexity = 1 + 决策节点数
决策节点：if / else if（elif）/ for / while / case / catch / 逻辑与或。
多文件聚合规则（全项目统一）：取【所有修改源代码文件 complexity 之和】，
方法数同理取总和。
"""

import re

# 控制流关键字，用于从“名字(...) {”形态中剔除假方法
_CONTROL_KEYWORDS = {
    "if", "for", "while", "switch", "catch", "else", "do", "try",
    "return", "new", "function", "synchronized", "raise", "with",
}

# Java/C# 方法：要求可见修饰符开头，显著降低控制流/普通调用误判
_JAVA_METHOD_RE = re.compile(
    r"(?:public|private|protected|static|final|abstract|synchronized|native|default)\s+"
    r"(?:[\w$][\w$.<>,\[\]?]*\s+)+"  # 返回类型（允许泛型/数组）
    r"([A-Za-z_$][\w$]*)\s*"
    r"\([^;{}]*\)\s*"
    r"(?:throws\s+[\w$.,\s]+)?\s*\{",
)

# C/C++ 普通函数形态：name(args) { （过滤控制关键字与全大写宏名）
_CFAMILY_FUNC_RE = re.compile(r"\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{")

_JS_FUNCTION_RE = re.compile(r"\bfunction\b")
_JS_ARROW_RE = re.compile(
    r"(?:[A-Za-z_$][\w$]*\s*=\s*)?"  # 可选赋值名
    r"(?:async\s*)?"
    r"(?:\([^()]*\)|[A-Za-z_$][\w$]*)\s*=>"
)
_JS_SHORTHAND_METHOD_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*\{")

_GO_FUNC_RE = re.compile(r"\bfunc\b(?:\s*\([^)]*\))?\s+([A-Za-z_]\w*)\s*\(")

_PYTHON_DEF_RE = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+[A-Za-z_]\w*[ \t]*\(", re.MULTILINE)


def analyze_source(file_extension: str, text: str) -> tuple[int, int]:
    """返回 (complexity, method_count)；不支持的语言返回 (0, 0)。"""
    ext = file_extension.lower()
    if not text:
        return 0, 0

    if ext == ".py":
        return _python_complexity(text), _count_matches(_PYTHON_DEF_RE, text)
    if ext in (".java",):
        return _c_family_complexity(text), _count_java_methods(text)
    if ext in (".js", ".ts", ".jsx", ".tsx"):
        return _c_family_complexity(text), _count_js_methods(text)
    if ext in (".c", ".cpp", ".cc", ".h", ".hpp"):
        return _c_family_complexity(text), _count_cfamily_funcs(text)
    if ext == ".cs":
        return _c_family_complexity(text), _count_java_methods(text)
    if ext == ".go":
        return _c_family_complexity(text), _count_matches(_GO_FUNC_RE, text)
    return 0, 0


# ---------------------------------------------------------------------------
# 圈复杂度
# ---------------------------------------------------------------------------

def _c_family_complexity(text: str) -> int:
    """Java/JS/TS/C/C++/C#/Go 通用决策点统计。"""
    # else if 整体只计 1 个决策：先摘出再统计裸 if，避免重复计数
    else_ifs = len(re.findall(r"\belse\s+if\b", text))
    masked = re.sub(r"\belse\s+if\b", " ", text)

    decisions = (
        else_ifs
        + len(re.findall(r"\bif\s*\(", masked))
        + len(re.findall(r"\bfor\s*\(", masked))
        + len(re.findall(r"\bwhile\s*\(", masked))
        + len(re.findall(r"\bcase\b", masked))
        + len(re.findall(r"\bcatch\s*\(", masked))
        + text.count("&&")
        + text.count("||")
    )
    return 1 + decisions


def _python_complexity(text: str) -> int:
    # elif 是独立决策点（Python 没有 else if 组合词）
    decisions = (
        len(re.findall(r"^\s*elif\b", text, re.MULTILINE))
        + len(re.findall(r"^\s*if\b", text, re.MULTILINE))
        + len(re.findall(r"^\s*for\b", text, re.MULTILINE))
        + len(re.findall(r"^\s*while\b", text, re.MULTILINE))
        + len(re.findall(r"^\s*except\b", text, re.MULTILINE))
        + len(re.findall(r"\band\b", text))
        + len(re.findall(r"\bor\b", text))
    )
    return 1 + decisions


# ---------------------------------------------------------------------------
# 方法/函数数量
# ---------------------------------------------------------------------------

def _count_matches(pattern: re.Pattern, text: str) -> int:
    return len(pattern.findall(text))


def _count_java_methods(text: str) -> int:
    return len(_JAVA_METHOD_RE.findall(text))


def _count_cfamily_funcs(text: str) -> int:
    names = _CFAMILY_FUNC_RE.findall(text)
    return sum(1 for name in names if name not in _CONTROL_KEYWORDS and not name.isupper())


def _count_js_methods(text: str) -> int:
    count = len(_JS_FUNCTION_RE.findall(text)) + len(_JS_ARROW_RE.findall(text))
    # 类/对象中的简写方法：name(args) { —— 排除控制关键字
    for name in _JS_SHORTHAND_METHOD_RE.findall(text):
        if name not in _CONTROL_KEYWORDS:
            count += 1
    return count
