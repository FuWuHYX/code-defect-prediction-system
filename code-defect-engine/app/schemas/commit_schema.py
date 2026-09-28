"""Commit 历史解析接口的请求 / 响应 Schema。"""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CommitParseRequest(BaseModel):
    """Commit 解析请求（字段与 Spring Boot 端契约保持 camelCase）。"""

    model_config = ConfigDict(populate_by_name=True)

    project_id: int = Field(alias="projectId", description="项目ID")
    local_path: str = Field(alias="localPath", description="本地仓库相对路径 ./repositories/{projectKey}")
    branch: str = Field(default="main", description="分支名")
    limit: int = Field(default=500, ge=1, le=5000, description="最多读取的 Commit 数量")


class CommitData(BaseModel):
    """单条 Commit 基础信息（本阶段不包含 Diff / 行数 / 文件数）。"""

    model_config = ConfigDict(populate_by_name=True)

    commit_hash: str = Field(alias="commitHash")
    short_hash: str = Field(alias="shortHash")
    parent_hash: Optional[str] = Field(default=None, alias="parentHash")
    author_name: Optional[str] = Field(default=None, alias="authorName")
    author_email: Optional[str] = Field(default=None, alias="authorEmail")
    committer_name: Optional[str] = Field(default=None, alias="committerName")
    commit_message: Optional[str] = Field(default=None, alias="commitMessage")
    commit_time: str = Field(alias="commitTime", description="格式 yyyy-MM-dd'T'HH:mm:ss（本地时间）")


class CommitParseResult(BaseModel):
    """Commit 解析结果。"""

    model_config = ConfigDict(populate_by_name=True)

    total: int = Field(description="本次实际返回的 Commit 数量")
    commits: List[CommitData] = Field(default_factory=list)
