"""基础日志配置。

日志格式包含：时间 | 日志级别 | 请求ID | 模块名称(logger name) | 日志内容。
X-Request-Id 由入口中间件写入 contextvar，可贯穿一次 HTTP 调用的全部日志；
非 HTTP 线程（后台任务）显示 "-"。
"""

import contextvars
import logging
import sys

# 时间 | 级别 | 请求ID | 模块 | 内容
LOG_FORMAT = ("%(asctime)s | %(levelname)-8s | %(request_id)s | "
              "%(name)-28s | %(message)s")
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_LOGGER_NAME = "code_defect_engine"

# 当前请求 ID（HTTP 中间件 set/reset）
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default="-"
)


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def setup_logging(level: str = "INFO") -> logging.Logger:
    """初始化全局日志配置，返回引擎主 logger。"""
    log_level = getattr(logging, str(level).upper(), logging.INFO)

    logging.basicConfig(
        level=log_level,
        format=LOG_FORMAT,
        datefmt=DATE_FORMAT,
        stream=sys.stdout,
        # 避免被 uvicorn / 重复调用时重复添加 handler
        force=True,
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(_RequestIdFilter())

    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(log_level)
    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    """获取子模块 logger，例如 get_logger(__name__)。"""
    if name is None or name == _LOGGER_NAME:
        return logging.getLogger(_LOGGER_NAME)
    return logging.getLogger(f"{_LOGGER_NAME}.{name}")
