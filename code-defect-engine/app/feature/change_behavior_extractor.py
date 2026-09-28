"""变更行为特征（Change Behavior Features）提取器。

特征分两类，本模块负责后者：
    修改范围：nf / nd / ns / entropy
    历史行为：nuc / age / ndev / exp / rexp / sexp

【防数据泄漏 —— 最高优先级】
对于目标 Commit C，只允许读取 C 的祖先历史（git log {C}^），
严禁扫描包含 C 及其之后提交的完整仓库历史，否则训练指标会虚高。
所有历史特征（nuc/age/ndev/exp/rexp/sexp）均在同一次 git log
调用中一次性扫描并聚合，避免 O(特征数 × 仓库历史) 的重复扫描。

口径固定（训练与论文保持一致）：
- nuc：目标修改文件在 C 之前【累计被修改次数之和】（sum 口径）
- age：目标文件距上一次修改天数（author date）的平均值；
  历史中从未修改的文件跳过；全部无历史时 age = 0
- ndev：历史上修改过目标文件的不同开发者并集
  （开发者标识优先 author_email，邮箱为空时用 author_name）
- exp：当前作者在 C 之前的提交总数（一个 Commit 计 1 次）
- rexp：上述提交中 author date 落在 C 之前 90 天窗口内的数量
- sexp：当前作者历史提交中，触达本次涉及子系统（第一层目录）的提交数

历史中发生过改名的文件按 C 时的路径名向前追溯（重命名前的历史不计入），
这是可解释的轻量近似。
"""

import math

from git import Commit

from app.feature.feature_utils import (
    RECENT_EXPERIENCE_SECONDS,
    directory_of,
    subsystem_of,
)
from app.schemas.diff_schema import CommitDiffResult
from app.schemas.feature_schema import ChangeBehaviorFeatures

# git log 记录分隔（ASCII RS）与字段分隔（ASCII US）；文件路径不会包含控制字符
_RECORD_SEP = "\x1e"
_FIELD_SEP = "\x1f"
_LOG_FORMAT = _RECORD_SEP + "%H" + _FIELD_SEP + "%ae" + _FIELD_SEP + "%an" + _FIELD_SEP + "%at"


def extract_behavior_features(
    repo,
    commit: Commit,
    diff_result: CommitDiffResult,
) -> tuple[ChangeBehaviorFeatures, int]:
    """计算全部变更行为特征，返回 (特征, 实际扫描的祖先 Commit 数)。"""
    files = diff_result.files

    # ---- 当前 Commit 的修改范围（与历史无关）----
    nf = len(files)
    current_paths = _all_current_paths(files)
    dirs = {directory_of(p) for p in current_paths}
    subsystems = {subsystem_of(p) for p in current_paths}
    nd, ns = len(dirs), len(subsystems)

    entropy = _entropy(files)

    # ---- 无父提交：所有历史特征为 0，不报错 ----
    if not commit.parents:
        empty = ChangeBehaviorFeatures(
            nf=nf, nd=nd, ns=ns, entropy=entropy,
            nuc=0, age=0, ndev=0, exp=0, rexp=0, sexp=0,
        )
        return empty, 0

    target_ts = commit.authored_date
    target_paths = set(_all_current_paths(files))
    current_dev = _dev_key(commit.author.email if commit.author else None,
                           commit.author.name if commit.author else None)

    # 单次历史扫描的聚合容器
    file_change_count: dict[str, int] = {}
    file_last_ts: dict[str, int] = {}
    file_devs: dict[str, set[str]] = {}
    exp = 0
    rexp = 0
    sexp = 0
    scanned = 0

    for dev_key, author_ts, touched in _iter_ancestor_changes(repo, commit.hexsha):
        scanned += 1
        # nuc / age / ndev：逐文件聚合
        touched_set = set(touched)
        for path in touched_set:
            file_change_count[path] = file_change_count.get(path, 0) + 1
            if path not in file_last_ts or author_ts > file_last_ts[path]:
                file_last_ts[path] = author_ts
            file_devs.setdefault(path, set()).add(dev_key)

        # 开发者经验：同一作者、每个 Commit 只计一次
        if dev_key == current_dev:
            exp += 1
            if target_ts - author_ts <= RECENT_EXPERIENCE_SECONDS:
                rexp += 1
            if any(subsystem_of(p) in subsystems for p in touched_set):
                sexp += 1

    # ---- 目标文件维度汇总 ----
    nuc = 0
    age_sum = 0.0
    age_files = 0
    dev_union: set[str] = set()
    for path in target_paths:
        nuc += file_change_count.get(path, 0)
        if path in file_last_ts:
            age_sum += (target_ts - file_last_ts[path]) / 86400.0
            age_files += 1
        dev_union |= file_devs.get(path, set())

    age = round(age_sum / age_files, 3) if age_files else 0.0

    result = ChangeBehaviorFeatures(
        nf=nf,
        nd=nd,
        ns=ns,
        entropy=entropy,
        nuc=nuc,
        age=age,
        ndev=len(dev_union),
        exp=float(exp),
        rexp=float(rexp),
        sexp=float(sexp),
    )
    return result, scanned


def _entropy(files) -> float:
    """修改分布熵：-Σ p_i log2 p_i；total=0 或单文件时为 0（天然防 log0）。"""
    weights = [max((f.added_lines or 0) + (f.deleted_lines or 0), 0) for f in files]
    total = sum(weights)
    if total <= 0:
        return 0.0
    entropy = 0.0
    for w in weights:
        if w <= 0:
            continue
        p = w / total
        entropy -= p * math.log2(p)
    return round(entropy, 6)


def _all_current_paths(files) -> list[str]:
    """目标 Commit 中每个修改条目的代表路径：优先新路径，删除时取旧路径。"""
    paths = []
    for f in files:
        path = f.new_file_path or f.old_file_path
        if path:
            paths.append(path)
    return paths


def _dev_key(email: str | None, name: str | None) -> str:
    """开发者标识：优先小写邮箱，邮箱为空时退回姓名。"""
    if email and email.strip():
        return "email:" + email.strip().lower()
    if name and name.strip():
        return "name:" + name.strip()
    return "unknown"


def _iter_ancestor_changes(repo, target_hash: str):
    """单次 git log 扫描目标 Commit 的全部祖先。

    使用 git log {target}^ 从拓扑上排除目标自身及其未来提交。
    产出 (dev_key, author_ts, touched_paths) 三元组。
    """
    out: str = repo.git.log(
        target_hash + "^",
        f"--format={_LOG_FORMAT}",
        "--name-only",
        "--no-renames",
    )
    for record in out.split(_RECORD_SEP):
        lines = record.splitlines()
        if not lines:
            continue
        header = lines[0]
        parts = header.split(_FIELD_SEP)
        if len(parts) < 4:
            continue
        # parts[0] 为 %H（此处不使用），1=email, 2=name, 3=author unix ts
        try:
            author_ts = int(parts[3])
        except ValueError:
            continue
        touched = [line for line in lines[1:] if line.strip()]
        yield _dev_key(parts[1], parts[2]), author_ts, touched
