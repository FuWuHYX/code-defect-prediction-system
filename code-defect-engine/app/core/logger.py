"""基础日志配置。

日志格式包含：时间 | 日志级别 | 模块名称(logger name) | 日志内容。
"""

import logging
import sys

# 时间 | 级别 | 模块 | 内容
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)-28s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_LOGGER_NAME = "code_defect_engine"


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

    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(log_level)
    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    """获取子模块 logger，例如 get_logger(__name__)。"""
    if name is None or name == _LOGGER_NAME:
        return logging.getLogger(_LOGGER_NAME)
    return logging.getLogger(f"{_LOGGER_NAME}.{name}")
