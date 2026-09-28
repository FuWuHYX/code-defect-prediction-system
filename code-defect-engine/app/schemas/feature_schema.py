"""代码特征提取相关 Schema。

接口：POST /api/engine/features/extract
所有对外字段使用 camelCase 别名；Python 内部一律使用 snake_case 属性访问。
"""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.feature.feature_utils import DEFAULT_FEATURE_VERSION


class FeatureExtractRequest(BaseModel):
    """特征提取请求（Engine 不连接 MySQL，只读取本地 Git 仓库）。"""

    model_config = ConfigDict(populate_by_name=True)

    project_id: Optional[int] = Field(default=None, alias="projectId", description="项目ID")
    commit_id: Optional[int] = Field(default=None, alias="commitId", description="commit_info 主键")
    local_path: str = Field(..., alias="localPath", description="本地仓库相对路径")
    commit_hash: str = Field(..., min_length=1, alias="commitHash", description="Commit Hash")
    feature_version: str = Field(
        default=DEFAULT_FEATURE_VERSION, alias="featureVersion", description="特征版本"
    )


class CodeFeatures(BaseModel):
    """代码特征：修改规模 + 代码结构复杂程度。"""

    model_config = ConfigDict(populate_by_name=True)

    la: float = Field(default=0, description="Lines Added 新增行数")
    ld: float = Field(default=0, description="Lines Deleted 删除行数")
    lt: float = Field(default=0, description="Lines of Code Before Change 修改前相关源码规模")
    complexity: float = Field(default=0, description="修改后相关源码圈复杂度近似值总和")
    method_count: int = Field(default=0, alias="methodCount", description="修改后相关源码方法/函数总数")


class ChangeBehaviorFeatures(BaseModel):
    """变更行为特征：修改范围 + 历史变更 + 开发者经验。"""

    model_config = ConfigDict(populate_by_name=True)

    nf: int = Field(default=0, description="修改文件数量")
    nd: int = Field(default=0, description="修改目录数量")
    ns: int = Field(default=0, description="修改子系统数量（第一层目录）")
    entropy: float = Field(default=0, description="修改分布熵")
    nuc: int = Field(default=0, description="相关文件历史累计修改次数（求和口径）")
    age: float = Field(default=0, description="相关文件距上次修改的平均天数")
    ndev: int = Field(default=0, description="相关文件历史参与开发者数量")
    exp: float = Field(default=0, description="当前作者此前提交总数")
    rexp: float = Field(default=0, description="当前作者近 90 天内提交数")
    sexp: float = Field(default=0, description="当前作者在相关子系统中的历史提交数")


class FeatureExtractResult(BaseModel):
    """特征提取结果 data 节点：两类特征统一生成一个结果。"""

    model_config = ConfigDict(populate_by_name=True)

    commit_id: Optional[int] = Field(default=None, alias="commitId")
    commit_hash: str = Field(..., alias="commitHash")
    feature_version: str = Field(DEFAULT_FEATURE_VERSION, alias="featureVersion")
    code_features: CodeFeatures = Field(default_factory=CodeFeatures, alias="codeFeatures")
    change_behavior_features: ChangeBehaviorFeatures = Field(
        default_factory=ChangeBehaviorFeatures, alias="changeBehaviorFeatures"
    )
