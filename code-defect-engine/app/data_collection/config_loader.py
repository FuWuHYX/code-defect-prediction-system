"""projects.yaml 配置解析与校验（纯函数，便于单测）。

安全约束：
    - name（=project_key）必须匹配 [A-Za-z0-9_-]+（与 repositories/ 目录白名单一致）；
    - url 仅允许 http:// 与 https://，且必须带主机名；
    - branch 非空，禁止控制字符；
    - max_commits 必须为正整数且不超过上限（防止误配超大型仓库）。
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List

NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
ALLOWED_SCHEMES = ("http", "https")
MAX_COMMITS_CEILING = 5000

DEFAULT_MAX_COMMITS = int(os.getenv("COLLECT_MAX_COMMITS", "800"))


class ProjectsConfigError(ValueError):
    """projects.yaml 配置非法，消息面向调用方。"""


@dataclass
class ProjectSpec:
    name: str
    url: str
    branch: str
    language: str = "java"
    description: str = ""
    max_commits: int = DEFAULT_MAX_COMMITS
    since: str = ""


def validate_project_spec(raw: dict, index: int) -> ProjectSpec:
    """校验单个项目配置项，非法即抛 ProjectsConfigError。"""
    if not isinstance(raw, dict):
        raise ProjectsConfigError(f"第 {index + 1} 个项目配置必须是映射（dict）")

    name = str(raw.get("name") or "").strip()
    if not name:
        raise ProjectsConfigError(f"第 {index + 1} 个项目缺少 name")
    if not NAME_PATTERN.fullmatch(name):
        raise ProjectsConfigError(
            f"项目 name 非法：{name!r}（只允许字母、数字、-、_）"
        )

    url = str(raw.get("url") or "").strip()
    if not url:
        raise ProjectsConfigError(f"项目 {name} 缺少 url")
    # 仅协议白名单 + 主机名非空；域名白名单由 sync_repository 复用校验
    if "://" not in url:
        raise ProjectsConfigError(f"项目 {name} 的 url 缺少协议：{url!r}")
    scheme = url.split("://", 1)[0].lower()
    if scheme not in ALLOWED_SCHEMES:
        raise ProjectsConfigError(
            f"项目 {name} 的 url 协议不受支持（仅允许 http/https）：{scheme}"
        )
    host = url.split("://", 1)[1].split("/", 1)[0]
    if not host:
        raise ProjectsConfigError(f"项目 {name} 的 url 缺少主机名：{url!r}")

    branch = str(raw.get("branch") or "").strip()
    if not branch:
        raise ProjectsConfigError(f"项目 {name} 缺少 branch")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in branch):
        raise ProjectsConfigError(f"项目 {name} 的 branch 含控制字符")

    max_commits = int(raw.get("max_commits") or DEFAULT_MAX_COMMITS)
    if max_commits < 1 or max_commits > MAX_COMMITS_CEILING:
        raise ProjectsConfigError(
            f"项目 {name} 的 max_commits 超出范围 [1, {MAX_COMMITS_CEILING}]："
            f"{max_commits}"
        )

    return ProjectSpec(
        name=name,
        url=url,
        branch=branch,
        language=str(raw.get("language") or "java").strip() or "java",
        description=str(raw.get("description") or "").strip(),
        max_commits=max_commits,
        since=str(raw.get("since") or "").strip(),
    )


def load_projects_yaml(path) -> List[ProjectSpec]:
    """读取并校验 projects.yaml；文件缺失 / 格式非法 / 项目重名均报错。"""
    import yaml  # 延迟导入：仅在采集脚本路径需要

    path = Path(path)
    if not path.exists():
        raise ProjectsConfigError(f"配置文件不存在：{path}")

    with open(path, "r", encoding="utf-8") as fh:
        payload = yaml.safe_load(fh) or {}

    raw_projects = payload.get("projects")
    if not isinstance(raw_projects, list) or not raw_projects:
        raise ProjectsConfigError("projects.yaml 必须包含非空 projects 列表")

    specs: List[ProjectSpec] = []
    seen: set = set()
    for i, raw in enumerate(raw_projects):
        spec = validate_project_spec(raw, i)
        if spec.name in seen:
            raise ProjectsConfigError(f"项目 name 重复：{spec.name}")
        seen.add(spec.name)
        specs.append(spec)
    return specs
