"""统一响应结构 Schema。

与 Spring Boot 后端保持一致的返回风格：
    {"code": 200, "message": "success", "data": {...}}

失败时额外携带可枚举的 errorCode（如 COMMIT_NOT_FOUND / FEATURE_NOT_FOUND），
调用方依据协议字段判定失败类型，禁止用 message 文本关键词猜测。
"""

from typing import Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """统一 API 响应包装。"""

    model_config = ConfigDict(populate_by_name=True)

    code: int = 200
    message: str = "success"
    data: Optional[T] = None
    error_code: Optional[str] = Field(
        default=None,
        serialization_alias="errorCode",
        description="失败错误码（成功时为 null），供调用方程序化处理",
    )
