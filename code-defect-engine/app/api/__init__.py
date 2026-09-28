"""API 路由聚合。

所有业务路由统一在 api_router 注册，由 main.py 挂载到 /api/engine 前缀下：
    GET  /api/engine/health
    POST /api/engine/features/extract
    POST /api/engine/semantic/extract
    POST /api/engine/semantic/train
    POST /api/engine/models/train
    POST /api/engine/predict
    POST /api/engine/predict/{commit_id}   Final Fusion 在线预测 + SHAP
    POST /api/engine/explain               可解释分析（旧模拟端点）
    POST /api/engine/explain/{commit_id}   LLM 风险解释（六段 JSON）
"""

from fastapi import APIRouter

from app.api.commit_api import router as commit_router
from app.api.diff_api import router as diff_router
from app.api.explanation_api import router as explanation_router
from app.api.feature_api import router as feature_router
from app.api.fusion_predict_api import router as fusion_predict_router
from app.api.health_api import router as health_router
from app.api.llm_explain_api import router as llm_explain_router
from app.api.model_api import router as model_router
from app.api.prediction_api import router as prediction_router
from app.api.repository_api import router as repository_router
from app.api.results_api import router as results_router
from app.api.semantic_api import router as semantic_router
from app.api.training_api import router as training_router

api_router = APIRouter()

api_router.include_router(health_router, tags=["健康检查"])
api_router.include_router(feature_router, prefix="/features", tags=["特征提取"])
api_router.include_router(model_router, prefix="/models", tags=["模型训练"])
api_router.include_router(results_router, prefix="/results", tags=["实验结果导出"])
api_router.include_router(semantic_router, prefix="/semantic", tags=["CodeBERT语义特征"])
api_router.include_router(prediction_router, tags=["缺陷预测"])
api_router.include_router(fusion_predict_router, tags=["Final Fusion在线预测"])
api_router.include_router(llm_explain_router, tags=["LLM风险解释"])
api_router.include_router(explanation_router, tags=["可解释分析"])
api_router.include_router(repository_router, prefix="/repository", tags=["Git仓库同步"])
api_router.include_router(commit_router, prefix="/commits", tags=["Commit历史解析"])
api_router.include_router(diff_router, prefix="/commits", tags=["Commit差异解析"])
api_router.include_router(training_router, prefix="/training", tags=["训练任务状态"])
