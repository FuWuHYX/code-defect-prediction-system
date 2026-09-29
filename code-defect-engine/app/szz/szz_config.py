"""SZZ 集中配置：关键词 / 排除规则 / 文件过滤 / 置信度 / 路径。

所有规则只允许在本文件调整，不允许散落在算法代码中硬编码；
全部支持环境变量覆盖，默认值即任务规则。
"""

import os
from pathlib import Path

from app.core.config import BASE_DIR

# ---------------------------------------------------------------
# 路径
# ---------------------------------------------------------------
SZZ_DATA_DIR: Path = Path(
    os.getenv("SZZ_DATA_DIR", str(BASE_DIR / "data" / "szz"))
)
SZZ_DIFF_CACHE_DIR: Path = SZZ_DATA_DIR / "diff"
SZZ_BLAME_CACHE_DIR: Path = SZZ_DATA_DIR / "blame"

OUTPUTS_DIR: Path = Path(
    os.getenv("SZZ_OUTPUTS_DIR", str(BASE_DIR / "outputs"))
)
RESULTS_DIR: Path = Path(
    os.getenv("SZZ_RESULTS_DIR", str(BASE_DIR / "results"))
)

# Bug-fix 候选审计（第六节）
BUGFIX_CANDIDATES_CSV: Path = RESULTS_DIR / "szz_bugfix_candidates.csv"
BUGFIX_CANDIDATES_JSON: Path = RESULTS_DIR / "szz_bugfix_candidates.json"

# SZZ 产物（第二十一~二十三、三十七节）
INDUCING_CANDIDATES_CSV: Path = OUTPUTS_DIR / "szz_inducing_candidates.csv"
EVIDENCE_CSV: Path = OUTPUTS_DIR / "szz_evidence.csv"
REVIEW_CSV: Path = OUTPUTS_DIR / "szz_review.csv"
SZZ_REPORT_JSON: Path = RESULTS_DIR / "szz_report.json"

# 人工审核回写审计（固定路径；dry-run / apply 均覆盖生成）
SZZ_IMPORT_REPORT_JSON: Path = RESULTS_DIR / "szz_import_report.json"
SZZ_IMPORT_REPORT_CSV: Path = RESULTS_DIR / "szz_import_report.csv"

# ---------------------------------------------------------------
# 一、Bug-fixing Commit Message 识别（大小写不敏感 + 单词边界）
# ---------------------------------------------------------------
# 英文：顺序按“长短语 -> 单词”排列，正则交替时优先匹配长词，
# 避免 fixes 被截成 fix 记录。
BUGFIX_KEYWORDS_EN: tuple = (
    "bug fix", "bugfix", "hotfix", "fixed", "fixes", "fix",
    "bug", "defect", "error", "issue", "patch", "correct",
    "repair", "regression", "crash", "exception", "resolved",
)
# 中文无单词边界概念，按子串匹配
BUGFIX_KEYWORDS_ZH: tuple = ("修复", "缺陷", "错误", "问题", "异常", "崩溃")

# ---------------------------------------------------------------
# 二、排除规则（仅当没有任何 bug-fix 关键词时生效；
#    明确 bug-fix 关键词可覆盖排除，例如 "docs: fix broken anchor"）
# ---------------------------------------------------------------
# reason 代码 -> 正则（IGNORECASE，DOT 无关）
EXCLUSION_RULES: dict = {
    # Merge commit（git 双亲元数据优先，消息规则兜底）
    "MERGE_COMMIT": r"^\s*merge\b",
    # 纯文档
    "DOCS_ONLY": r"(?:^|[\s\[(])docs?\b|documentation|\breadme\b",
    # 纯格式 / 风格
    "FORMAT_ONLY": r"\bformat(?:ting)?\b|\bstyle\b|\blint\b",
    # 纯重构
    "REFACTOR_ONLY": r"\brefactors?\b",
    # 纯测试
    "TEST_ONLY": r"\btests?\b",
    # 纯 CI / workflow
    "CI_ONLY": r"\bci\b|\bworkflows?\b",
    # 纯版本发布
    "RELEASE_ONLY": r"\breleases?\b|\bbump\s+(?:the\s+)?version\b|version\s+bump\b",
}
# Conventional Commits 前缀（docs:/style:/refactor:/test:/ci: 等）
CONVENTIONAL_PREFIX_RULES: dict = {
    "DOCS_ONLY": ("docs",),
    "FORMAT_ONLY": ("style", "format"),
    "REFACTOR_ONLY": ("refactor",),
    "TEST_ONLY": ("test", "tests"),
    "CI_ONLY": ("ci", "chore", "build"),
}

# ---------------------------------------------------------------
# 三、文件过滤
# ---------------------------------------------------------------
# 只分析文本源码（第九节清单 + 本仓库实际语言）
ALLOWED_SOURCE_EXTENSIONS: frozenset = frozenset({
    "java", "py", "js", "ts", "vue",
    "c", "cpp", "cc", "h", "hpp",
    "cs", "go", "rs", "php", "rb",
    "kt", "kts", "scala",
    "sql", "xml", "yml", "yaml",
    "properties", "gradle",
})
# 特殊白名单文件名（无扩展名 / 复合名）
ALLOWED_SOURCE_BASENAMES: frozenset = frozenset({
    "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle",
    "Dockerfile", "Makefile",
})
# Lock / 依赖清单大文件（第十节）
EXCLUDED_BASENAMES: frozenset = frozenset({
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "npm-shrinkwrap.json",
    "composer.lock", "gemfile.lock", "poetry.lock", "pipfile.lock",
    "cargo.lock", "go.sum",
})
# 路径片段黑名单（依赖目录 / 构建产物 / vendor / CI 配置目录）
EXCLUDED_PATH_PARTS: frozenset = frozenset({
    "node_modules", "target", "dist", "build", "vendor", "vendors",
    "out", "bin", "obj", ".git", ".github", ".gradle", ".mvn",
    ".idea", "generated", "gen", "third_party", "third-party",
})
# minified / generated 文件名特征（小写包含匹配）
GENERATED_FILE_MARKERS: tuple = (
    ".min.js", ".min.css", ".bundle.js",
    ".generated.", ".designer.cs", ".g.cs",
)
# 二进制扩展名兜底（Git 的 Binary 检测优先，这里双保险）
BINARY_EXTENSIONS: frozenset = frozenset({
    "png", "jpg", "jpeg", "gif", "bmp", "ico", "svg", "webp",
    "mp3", "wav", "mp4", "avi", "mov", "webm",
    "zip", "tar", "gz", "7z", "rar",
    "pdf", "jar", "war", "class", "dll", "exe", "so", "dylib",
    "woff", "woff2", "ttf", "eot", "otf",
    "bin", "dat",
})

# ---------------------------------------------------------------
# 四、行级过滤
# ---------------------------------------------------------------
# 扩展名 -> 注释风格集合：slash(//)、block(/* */)、hash(#)、sql-dash(--)、xml(<!--)
COMMENT_STYLES_BY_EXT: dict = {
    "java": ("slash", "block", "star"),
    "js": ("slash", "block", "star"),
    "jsx": ("slash", "block", "star"),
    "ts": ("slash", "block", "star"),
    "vue": ("slash", "block", "star", "xml"),
    "c": ("slash", "block", "star"),
    "cpp": ("slash", "block", "star"),
    "cc": ("slash", "block", "star"),
    "h": ("slash", "block", "star"),
    "hpp": ("slash", "block", "star"),
    "cs": ("slash", "block", "star"),
    "go": ("slash", "block", "star"),
    "rs": ("slash", "block", "star"),
    "php": ("slash", "block", "star", "hash"),
    "rb": ("hash",),
    "py": ("hash",),
    "kt": ("slash", "block", "star"),
    "kts": ("slash", "block", "star"),
    "scala": ("slash", "block", "star"),
    "sql": ("dash", "block", "star"),
    "gradle": ("slash", "block", "star"),
    "properties": ("hash",),
    "yml": ("hash",),
    "yaml": ("hash",),
    "xml": ("xml",),
}

# ---------------------------------------------------------------
# 五、置信度与噪声阈值
# ---------------------------------------------------------------
CONFIDENCE_LEVELS = ("HIGH", "MEDIUM", "LOW")
CONFIDENCE_RANK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}

# 单文件删除行数超过该阈值视为 large delete（整文件/大块重写噪声）
LARGE_DELETE_LINES = int(os.getenv("SZZ_LARGE_DELETE_LINES", "100"))
# 单条 diff 行最大长度（防止极端 minified 行，正常源码不会到）
MAX_LINE_LENGTH = int(os.getenv("SZZ_MAX_LINE_LENGTH", "20000"))

# ---------------------------------------------------------------
# 五-补、B-SZZ 噪声控制（rename / whitespace / move 敏感度）
# ---------------------------------------------------------------
# git diff / blame -M 的重命名相似度阈值（百分比，越小越容易判定 rename）
SZZ_RENAME_SIMILARITY = int(os.getenv("SZZ_RENAME_SIMILARITY", "50"))
# blame 阶段是否启用行移动检测（-M）：纯重排/搬运导致的行不再误判为新引入
SZZ_BLAME_DETECT_MOVES = os.getenv("SZZ_BLAME_DETECT_MOVES", "1") != "0"
# blame 是否忽略空白差异（-w）
SZZ_BLAME_IGNORE_WHITESPACE = os.getenv("SZZ_BLAME_IGNORE_WHITESPACE", "1") != "0"

# ---------------------------------------------------------------
# 六、标签来源
# ---------------------------------------------------------------
LABEL_SOURCE_SZZ = "SZZ"
PROTECTED_SOURCES = frozenset({"MANUAL", "DATASET"})

# 人工审核结果
REVIEW_ACCEPT = "ACCEPT"
REVIEW_REJECT = "REJECT"
REVIEW_UNCERTAIN = "UNCERTAIN"
REVIEW_VALID = frozenset({REVIEW_ACCEPT, REVIEW_REJECT, REVIEW_UNCERTAIN})
