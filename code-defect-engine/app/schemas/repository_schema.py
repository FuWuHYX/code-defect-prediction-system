"""Git 仓库同步接口的请求 / 响应 Schema。"""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class RepositorySyncRequest(BaseModel):
    """仓库同步请求（字段与 Spring Boot 端契约保持 camelCase）。"""

    model_config = ConfigDict(populate_by_name=True)

    project_id: int = Field(alias="projectId", description="项目ID")
    repository_url: str = Field(alias="repositoryUrl", description="Git 仓库地址")
    branch: str = Field(default="main", description="分支名")
    local_path: str = Field(alias="localPath", description="期望的本地相对路径，如 ./repositories/spring-petclinic")


class RepositorySyncData(BaseModel):
    """仓库同步结果数据。"""

    model_config = ConfigDict(populate_by_name=True)

    status: Literal["SUCCESS", "FAILED"]
    local_path: Optional[str] = Field(default=None, alias="localPath")
    branch: Optional[str] = None
    head_hash: Optional[str] = Field(default=None, alias="headHash")
    operation: Optional[Literal["CLONE", "PULL"]] = None
    error: Optional[str] = None
