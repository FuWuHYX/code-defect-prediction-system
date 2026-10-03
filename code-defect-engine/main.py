"""Code Defect Engine 服务入口。

启动方式：
    uvicorn main:app --reload --port 8000
或：
    python main.py

安全说明：
    - 内部鉴权：由环境变量 ENGINE_INTERNAL_TOKEN 提供，Spring Boot 调用时
      携带请求头 X-Engine-Token；为空表示未启用（仅本地开发，启动时告警）。
    - CORS：来源白名单化（ENGINE_ALLOWED_ORIGINS），不使用 "*" + credentials。
    - Docs：ENGINE_DOCS_ENABLED=false 时关闭 /docs /redoc /openapi.json。
"""

import uuid

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import api_router
from app.api.analysis_api import router as internal_analysis_router
from app.api.fusion_training_api import router as internal_fusion_router
from app.api.szz_label_api import router as internal_szz_router
from app.core.config import settings
from app.core.logger import get_logger, request_id_var, setup_logging

# 初始化日志（时间 | 级别 | 请求ID | 模块 | 内容）
setup_logging(settings.LOG_LEVEL)
logger = get_logger(__name__)

# 内部鉴权请求头名（与 Spring Boot 约定一致）
ENGINE_TOKEN_HEADER = "X-Engine-Token"
# 链路追踪请求头：Server 透传 / 引擎缺省时生成，并在响应头回写
REQUEST_ID_HEADER = "X-Request-Id"

# 免内部鉴权的路径：健康检查 + 根路径 + 开启时的 OpenAPI 文档页
_AUTH_EXEMPT_PATHS = {
    "/",
    "/health",
    f"{settings.API_PREFIX}/health",
    "/docs",
    "/redoc",
    "/openapi.json",
}

# 是否开放交互式文档（生产 / 答辩模式可关闭）
_docs_kwargs = (
    {}
    if settings.DOCS_ENABLED
    else {"docs_url": None, "redoc_url": None, "openapi_url": None}
)

# 创建 FastAPI 应用
app = FastAPI(
    title=settings.APP_NAME,
    description="基于代码特征与大语言模型融合的代码变更缺陷预测 AI 引擎（基础工程阶段）",
    version="0.1.0",
    **_docs_kwargs,
)

# CORS：仅放行配置的来源；来源为空时不允许浏览器跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=bool(settings.ALLOWED_ORIGINS),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[REQUEST_ID_HEADER],
)


@app.middleware("http")
async def verify_internal_token(request: Request, call_next):
    """内部鉴权中间件：校验 X-Engine-Token（fail-closed）。

    - 已配置 ENGINE_INTERNAL_TOKEN：豁免路径放行，其余请求必须携带正确 token，否则 401。
    - 未配置 ENGINE_INTERNAL_TOKEN：
        * 默认拒绝（503）——防止生产/演示部署漏配 token 时 /internal/** 写标签、
          训练等破坏性接口裸奔；
        * 仅当显式设置 ENGINE_ALLOW_UNAUTHENTICATED=true（本地开发/测试）时放行。
    - token 绝不写入日志。
    """
    expected = settings.INTERNAL_TOKEN
    if request.url.path in _AUTH_EXEMPT_PATHS:
        return await call_next(request)
    if expected:
        if request.headers.get(ENGINE_TOKEN_HEADER) != expected:
            return JSONResponse(
                status_code=401,
                content={
                    "code": 401,
                    "message": "engine unauthorized",
                    "data": None,
                    "errorCode": "ENGINE_UNAUTHORIZED",
                },
            )
    elif not settings.ALLOW_UNAUTHENTICATED:
        return JSONResponse(
            status_code=503,
            content={
                "code": 503,
                "message": "engine internal auth not configured",
                "data": None,
                "errorCode": "ENGINE_AUTH_NOT_CONFIGURED",
            },
        )
    return await call_next(request)


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    """链路追踪：透传或生成 X-Request-Id，写入日志上下文并回写响应头。

    Server 调用引擎时透传同一 ID，可在两侧日志按 ID 串联整条调用链。
    最后注册 → 最外层执行，401 等鉴权拒绝响应也会带上该头。
    """
    rid = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex
    token = request_id_var.set(rid)
    try:
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
        return response
    finally:
        request_id_var.reset(token)


# 注册业务路由：/api/engine/**
app.include_router(api_router, prefix=settings.API_PREFIX)

# 内部长任务路由（仅 Spring Boot 经 X-Engine-Token 调用，鉴权中间件同样生效）：
#   /internal/fusion/**  Final Fusion 线上模型 Web 化训练
#   /internal/szz/**、/internal/labels/**  SZZ 缺陷标注 Web 化
app.include_router(internal_fusion_router, prefix="/internal",
                   tags=["内部接口-Final Fusion训练"])
app.include_router(internal_szz_router, prefix="/internal",
                   tags=["内部接口-SZZ缺陷标注"])
app.include_router(internal_analysis_router, prefix="/internal",
                   tags=["内部接口-模型分析"])


@app.get("/", tags=["根路径"], summary="服务信息")
def root() -> dict:
    """根路径，返回服务基本信息。"""
    return {
        "code": 200,
        "message": "success",
        "data": {
            "service": settings.SERVICE_CODE,
            "name": settings.APP_NAME,
            "docs": "/docs" if settings.DOCS_ENABLED else None,
            "health": "/health",
        },
    }


@app.get("/health", tags=["健康检查"], summary="根级健康检查（供服务控制台 Manager 探活）")
def root_health() -> dict:
    """根级健康检查，免内部 token；与 /api/engine/health 同结构，供 8123 Manager 探活。"""
    return {
        "code": 200,
        "message": "success",
        "data": {
            "service": settings.SERVICE_CODE,
            "status": "UP",
        },
    }


if __name__ == "__main__":
    if not settings.INTERNAL_TOKEN:
        if settings.ALLOW_UNAUTHENTICATED:
            logger.warning(
                "ENGINE_INTERNAL_TOKEN 未配置且已显式开启 ENGINE_ALLOW_UNAUTHENTICATED："
                "内部接口未鉴权，仅限本地开发使用，严禁用于生产/演示部署"
            )
        else:
            logger.warning(
                "ENGINE_INTERNAL_TOKEN 未配置：内部接口将以 503 拒绝所有请求。"
                "本地开发请配置 token，或显式设置 ENGINE_ALLOW_UNAUTHENTICATED=true"
            )
    logger.info("starting %s on %s:%s", settings.APP_NAME, settings.APP_HOST, settings.APP_PORT)
    uvicorn.run(
        "main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=False,
    )
