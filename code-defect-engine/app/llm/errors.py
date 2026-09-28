"""LLM 解释阶段协议化错误码。

调用方（FastAPI 端点 / Spring Boot）按 error_code 驱动状态机，
禁止依赖 message 文本匹配。
"""


class LlmError(RuntimeError):
    """LLM 解释失败基类（携带可枚举 error_code 与实际错误信息）。"""

    def __init__(self, message: str, error_code: str = "LLM_ERROR"):
        super().__init__(message)
        self.error_code = error_code


class LlmConfigError(LlmError):
    """缺少 base_url / api_key 等必要配置。"""

    def __init__(self, message: str):
        super().__init__(message, error_code="LLM_NOT_CONFIGURED")


class LlmTimeoutError(LlmError):
    """LLM 请求超时。"""

    def __init__(self, message: str):
        super().__init__(message, error_code="LLM_TIMEOUT")


class LlmUnavailableError(LlmError):
    """LLM 网关不可达 / 连接失败。"""

    def __init__(self, message: str):
        super().__init__(message, error_code="LLM_UNAVAILABLE")


class LlmHttpError(LlmError):
    """LLM 网关返回非 200（含 429 / 500 / 鉴权失败等）。"""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message, error_code="LLM_HTTP_ERROR")
        self.status_code = status_code


class LlmResponseError(LlmError):
    """LLM 200 响应结构异常（缺 choices 等）。"""

    def __init__(self, message: str):
        super().__init__(message, error_code="LLM_RESPONSE_INVALID")


class LlmJsonParseError(LlmError):
    """LLM 输出无法解析为约定 JSON（围栏/杂质/字段缺失/类型错误）。"""

    def __init__(self, message: str):
        super().__init__(message, error_code="LLM_JSON_PARSE_ERROR")
