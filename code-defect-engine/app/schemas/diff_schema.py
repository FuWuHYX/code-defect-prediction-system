"""Git Commit Diff 解析接口的请求 / 响应 Schema。"""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CommitDiffRequest(BaseModel):
    """Commit Diff 解析请求（字段与 Spring Boot 端契约保持 camelCase）。"""

    model_config = ConfigDict(populate_by_name=True)

    local_path: str = Field(alias="localPath", description="本地仓库相对路径 ./repositories/{projectKey}")
    commit_hash: str = Field(alias="commitHash", description="目标 Commit 完整 Hash")


class CommitFileDiff(BaseModel):
    """单个修改文件的 Diff 信息。"""

    model_config = ConfigDict(populate_by_name=True)

    old_file_path: Optional[str] = Field(default=None, alias="oldFilePath")
    new_file_path: Optional[str] = Field(default=None, alias="newFilePath")
    file_name: Optional[str] = Field(default=None, alias="fileName")
    file_extension: Optional[str] = Field(default=None, alias="fileExtension")
    change_type: str = Field(alias="changeType", description="ADD / MODIFY / DELETE / RENAME")
    added_lines: int = Field(default=0, alias="addedLines")
    deleted_lines: int = Field(default=0, alias="deletedLines")
    # 二进制文件为 None；本阶段不返回 oldContent / newContent
    diff_text: Optional[str] = Field(default=None, alias="diffText")


class CommitDiffResult(BaseModel):
    """整个 Commit 的 Diff 解析结果。"""

    model_config = ConfigDict(populate_by_name=True)

    commit_hash: str = Field(alias="commitHash")
    added_lines: int = Field(default=0, alias="addedLines")
    deleted_lines: int = Field(default=0, alias="deletedLines")
    changed_files: int = Field(default=0, alias="changedFiles")
    files: List[CommitFileDiff] = Field(default_factory=list)
