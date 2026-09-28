"""特征提取公共常量与工具函数。

特征分两大类（与课题《基于代码特征与变更行为融合的软件缺陷风险预测》对应）：
- 代码特征 Code Features：la / ld / lt / complexity / method_count
- 变更行为特征 Change Behavior Features：
  nf / nd / ns / entropy / nuc / age / ndev / exp / rexp / sexp
"""

import posixpath

# 当前特征版本。算法调整时升级为 v2/v3，保证历史实验数据可复现。
DEFAULT_FEATURE_VERSION = "v1"

# REXP 时间窗口：当前 Commit 之前最近 90 天（统一常量，禁止散落魔法数字）
RECENT_EXPERIENCE_DAYS = 90
RECENT_EXPERIENCE_SECONDS = RECENT_EXPERIENCE_DAYS * 24 * 3600

# 参与代码规模 / 复杂度 / 方法数统计的源代码后缀
CODE_EXTENSIONS = frozenset({
    ".java",
    ".py",
    ".js", ".ts", ".jsx", ".tsx",
    ".c", ".cpp", ".cc", ".h", ".hpp",
    ".cs",
    ".go",
})

# 复杂度分析支持的语言后缀（CODE_EXTENSIONS 的子集，其余语言跳过结构分析）
COMPLEXITY_SUPPORTED = frozenset({
    ".java", ".py", ".js", ".ts", ".jsx", ".tsx",
    ".c", ".cpp", ".cc", ".h", ".hpp", ".cs", ".go",
})


def get_extension(path: str | None) -> str:
    """获取小写后缀（含点），如 UserService.java -> .java。"""
    if not path:
        return ""
    return posixpath.splitext(path)[1].lower()


def is_code_file(path: str | None) -> bool:
    """是否按源代码文件参与 LT / Complexity / Method Count 统计。"""
    return get_extension(path) in CODE_EXTENSIONS


def subsystem_of(path: str) -> str:
    """子系统定义：文件路径的第一层有效目录。

    本项目没有严格的模块划分，统一约定：
        src/main/java/... -> src
        docs/guide.md     -> docs
        README.md         -> "."（仓库根目录自身作为一个子系统桶）
    """
    head = path.split("/", 1)[0]
    return head if head and head != path else "."


def directory_of(path: str) -> str:
    """文件所在目录；根目录文件归为 '.'。"""
    parent = posixpath.dirname(path)
    return parent if parent else "."


def count_loc(text: str) -> int:
    """统计有效源代码行：去除首尾空白后的非空行。

    不做语言级注释精确剔除（轻量、稳定、可解释），空行不计入规模。
    """
    return sum(1 for line in text.splitlines() if line.strip())
