"""SZZ 缺陷标注 Web 化内部接口（X-Engine-Token 鉴权，不直接暴露浏览器）。

挂载于 /internal 前缀：
    POST /internal/szz/tasks          启动项目级 SZZ 后台分析（候选只读，不写标签）
    GET  /internal/szz/tasks/active   查询项目当前活动任务（409 后前端接续轮询）
    GET  /internal/szz/tasks/{id}     查询 SZZ 任务进度 / 阶段统计 / 错误
    GET  /internal/szz/runs           最近 N 次运行历史（参数 / 候选数 / 耗时）
    GET  /internal/szz/candidates     读取候选产物（分页 + 证据 + 审核状态）
    POST /internal/szz/apply          保存审核决策；mode=review 仅试算，
                                      mode=apply 写回 defect_label=1 / SZZ
    GET  /internal/labels/stats       标签 1/0/NULL 计数与来源分布（可按项目）

并发上同一项目同一时刻仅允许一个 SZZ 任务（按项目加锁，不同项目可并行）。
"""

import threading
from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.logger import get_logger
from app.finetune.data_source import connect_db
from app.git.git_utils import resolve_repo_dir
from app.szz import web_store
from app.szz.git_szz import SzzGitError
from app.szz.pipeline import run_szz
from app.szz.szz_config import CONFIDENCE_LEVELS, REVIEW_ACCEPT, REVIEW_REJECT
from app.schemas.common import ApiResponse
from app.training.background_tasks import TASKS_DIR, BackgroundTaskStore

router = APIRouter()
logger = get_logger(__name__)

TASK_KIND = "szz"
# 单次 apply 提交决策条数上限（防止超大 body 打满线程/事务）
MAX_DECISIONS_PER_REQUEST = 500
# 候选分页单页上限
PAGE_SIZE_CEILING = 200

STEPS = [
    {"key": "validating", "label": "校验项目与本地仓库"},
    {"key": "running", "label": "执行 SZZ（git diff / blame）"},
    {"key": "exporting", "label": "导出候选与逐行证据"},
    {"key": "finalizing", "label": "生成审核工作数据"},
]


class SzzTaskRegistry:
    """按项目隔离的 SZZ 任务存储注册表。

    每个项目一个独立目录（results/background_tasks/szz/project_<id>/）与
    串行执行器：同项目互斥、跨项目可并行；任务文件保留期由 BackgroundTaskStore
    负责清理。按 task_id 查询时先查内存注册表，再回退磁盘扫描。
    """

    def __init__(self, base_dir=TASKS_DIR / TASK_KIND):
        self.base_dir = base_dir
        self._stores: Dict[int, BackgroundTaskStore] = {}
        self._lock = threading.Lock()
        # 「启动中」项目占位：把 active 判空 + create 收敛为原子操作，
        # 防止并发 POST 通过先查后建竞态为同一项目起两条 SZZ 任务。
        self._starting: set = set()

    def try_reserve(self, project_id) -> bool:
        """原子占位项目启动名额；False 表示同项目已有启动流程在进行。"""
        project_id = int(project_id)
        with self._lock:
            if project_id in self._starting:
                return False
            self._starting.add(project_id)
            return True

    def release(self, project_id) -> None:
        with self._lock:
            self._starting.discard(int(project_id))

    def store_for(self, project_id: int) -> BackgroundTaskStore:
        project_id = int(project_id)
        with self._lock:
            store = self._stores.get(project_id)
            if store is None:
                store = BackgroundTaskStore(
                    TASK_KIND,
                    tasks_dir=self.base_dir / f"project_{project_id}",
                )
                self._stores[project_id] = store
            return store

    def active_task(self, project_id: int) -> Optional[dict]:
        active_id = self.store_for(project_id).find_active_id()
        if not active_id:
            return None
        return self.store_for(project_id).get(active_id)

    def get_task(self, task_id: str) -> Optional[dict]:
        for store in list(self._stores.values()):
            task = store.get(task_id)
            if task is not None and task.get("kind") == TASK_KIND:
                return task
        # 引擎重启后内存为空：磁盘扫描各项目目录
        if self.base_dir.exists():
            for path in self.base_dir.glob(f"project_*/{task_id}.json"):
                try:
                    pid = int(path.parent.name.replace("project_", ""))
                except ValueError:
                    continue
                task = self.store_for(pid).get(task_id)
                if task is not None and task.get("kind") == TASK_KIND:
                    return task
        return None


registry = SzzTaskRegistry()


# ---------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------

class SzzRunRequest(BaseModel):
    projectId: int = Field(..., gt=0)
    limit: Optional[int] = Field(default=None, ge=1,
                                 description="最多处理的 Bug-fix Commit 数")
    minConfidence: str = "LOW"
    since: Optional[str] = None
    until: Optional[str] = None
    forceRefresh: bool = False

    @field_validator("minConfidence")
    @classmethod
    def _check_confidence(cls, v: str) -> str:
        v = (v or "LOW").upper()
        if v not in CONFIDENCE_LEVELS:
            raise ValueError(f"minConfidence 必须是 {CONFIDENCE_LEVELS} 之一")
        return v

    @field_validator("since", "until")
    @classmethod
    def _check_date(cls, v):
        if v is None or str(v).strip() == "":
            return None
        datetime.strptime(str(v).strip()[:10], "%Y-%m-%d")
        return str(v).strip()[:10]

    @model_validator(mode="after")
    def _check_date_order(self):
        if self.since and self.until and self.since > self.until:
            raise ValueError("since 不能晚于 until（开始日期必须早于结束日期）")
        return self


class SzzDecisionItem(BaseModel):
    commitId: int = Field(..., gt=0)
    decision: str
    note: Optional[str] = ""

    @field_validator("decision")
    @classmethod
    def _check_decision(cls, v: str) -> str:
        v = (v or "").strip().upper()
        if v not in (REVIEW_ACCEPT, REVIEW_REJECT):
            raise ValueError("decision 必须为 ACCEPT 或 REJECT")
        return v

    @field_validator("note")
    @classmethod
    def _check_note(cls, v):
        if v is None:
            return ""
        return str(v).strip()[:500]


class SzzApplyRequest(BaseModel):
    projectId: int = Field(..., gt=0)
    mode: str = "apply"
    decisions: List[SzzDecisionItem] = Field(
        default_factory=list,
        max_length=MAX_DECISIONS_PER_REQUEST,
    )

    @field_validator("mode")
    @classmethod
    def _check_mode(cls, v: str) -> str:
        v = (v or "apply").strip().lower()
        if v not in ("review", "apply"):
            raise ValueError("mode 必须为 review 或 apply")
        return v


# ---------------------------------------------------------------
# 同步预检 / 后台执行
# ---------------------------------------------------------------

def _fetch_project(project_id: int) -> dict:
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, project_name, local_path FROM project "
                "WHERE id = %s AND is_deleted = 0",
                (project_id,),
            )
            return cur.fetchone()
    finally:
        conn.close()


def _precheck(req: SzzRunRequest) -> dict:
    project = _fetch_project(req.projectId)
    if not project:
        raise SzzGitError(f"项目不存在或已被删除：id={req.projectId}")
    local_path = project.get("local_path")
    if not local_path:
        raise SzzGitError(f"项目 id={req.projectId} 未配置本地仓库路径，无法执行 SZZ")
    # resolve_repo_dir 会拒绝绝对路径 / 穿越路径；目录不存在同样拒绝
    repo_dir = resolve_repo_dir(local_path)
    if not repo_dir.is_dir():
        raise SzzGitError(f"本地仓库目录不存在：{repo_dir}")
    return {"projectId": req.projectId, "projectName": project.get("project_name"),
            "localPath": local_path}


def _eta_reference(project_id: int, req: SzzRunRequest) -> Optional[dict]:
    """从最近运行历史找相同参数的成功运行，作为 ETA 参考。"""
    params = {
        "limit": req.limit, "minConfidence": req.minConfidence,
        "since": req.since, "until": req.until,
        "forceRefresh": req.forceRefresh,
    }
    for row in web_store.load_run_history(project_id):
        if row.get("params") == params and row.get("runtimeSeconds"):
            return {
                "lastRuntimeSeconds": row.get("runtimeSeconds"),
                "lastGeneratedAt": row.get("generatedAt"),
                "lastCandidateCount": row.get("candidateCount"),
            }
    # 参数不同也给最近一次耗时做参考
    latest = web_store.load_run_history(project_id, limit=1)
    if latest and latest[0].get("runtimeSeconds"):
        return {
            "lastRuntimeSeconds": latest[0].get("runtimeSeconds"),
            "lastGeneratedAt": latest[0].get("generatedAt"),
            "lastCandidateCount": latest[0].get("candidateCount"),
            "paramsChanged": True,
        }
    return None


def _run_task(task_id: str, req: SzzRunRequest, progress) -> None:
    """线程主体：pipeline 只读分析 → 项目级产物导出 → 任务结果落盘。"""
    params = {
        "limit": req.limit, "minConfidence": req.minConfidence,
        "since": req.since, "until": req.until,
        "forceRefresh": req.forceRefresh,
    }
    progress("running", 12, "正在识别 Bug-fix 并逐提交执行 blame（耗时取决于提交数）")
    result = run_szz(
        req.projectId, limit=req.limit, since=req.since, until=req.until,
        min_confidence=req.minConfidence, force_refresh=req.forceRefresh,
    )
    progress("exporting", 82, "正在导出候选与逐行证据")
    meta = web_store.persist_run(req.projectId, result, params, task_id=task_id)

    progress("finalizing", 95, "正在汇总阶段统计")
    store = registry.store_for(req.projectId)
    store.update(task_id, result={
        "projectId": req.projectId,
        "generatedAt": meta["generatedAt"],
        "candidateCount": result.report["exported_candidates"],
        "report": meta["report"],
    })


# ---------------------------------------------------------------
# 端点（注意：/tasks/active 必须声明在 /tasks/{task_id} 之前）
# ---------------------------------------------------------------

@router.post("/szz/tasks", summary="启动项目级 SZZ 后台分析")
def start_szz_task(req: SzzRunRequest) -> ApiResponse:
    # 按项目原子占位：同项目互斥（含「启动中」窗口），不同项目可并行
    if not registry.try_reserve(req.projectId):
        return _conflict_response(req.projectId)
    try:
        # 占位后再判空：拦截已存在的活动任务（跨请求串行，不会与创建竞态）
        active = registry.active_task(req.projectId)
        if active is not None:
            return _conflict_response(req.projectId, active)
        try:
            precheck = _precheck(req)
        except SzzGitError as e:
            logger.warning("szz precheck rejected: %s", e)
            return ApiResponse(code=400, message=f"SZZ 启动失败：{e}")
        except Exception as e:  # noqa: BLE001 - MySQL 不可达等环境问题
            logger.exception("szz precheck crashed")
            return ApiResponse(code=400, message=f"SZZ 启动失败：{e}")

        eta = _eta_reference(req.projectId, req)
        store = registry.store_for(req.projectId)
        task = store.create(steps=STEPS,
                            stats={"precheck": precheck, "eta": eta,
                                   "projectId": req.projectId})
        store.submit(task["task_id"],
                     lambda progress: _run_task(task["task_id"], req, progress))
        logger.info("szz task submitted: %s project=%s", task["task_id"], req.projectId)
        return ApiResponse(data={"taskId": task["task_id"], "status": task["status"]})
    finally:
        registry.release(req.projectId)


def _conflict_response(project_id: int, active: Optional[dict] = None) -> ApiResponse:
    """409：同项目已有 SZZ 任务进行中 / 正在启动，携带 taskId 供前端接续。"""
    if active is None:
        active = registry.active_task(project_id)
    if active is None:
        return ApiResponse(code=409, message="该项目已有 SZZ 分析任务正在启动，请稍后重试")
    return ApiResponse(
        code=409,
        message=f"该项目已有 SZZ 分析任务进行中（{active['task_id']}），"
                "请等待完成或接续查询当前任务",
        data={"taskId": active["task_id"], "status": active.get("status")},
    )


@router.get("/szz/tasks/active", summary="查询项目当前活动 SZZ 任务")
def get_active_szz_task(projectId: int = Query(..., gt=0)) -> ApiResponse:
    task = registry.active_task(projectId)
    if task is None:
        return ApiResponse(data=None, message="当前无进行中的 SZZ 任务")
    return ApiResponse(data=task)


@router.get("/szz/tasks/{task_id}", summary="查询 SZZ 分析任务")
def get_szz_task(task_id: str) -> ApiResponse:
    task = registry.get_task(task_id)
    if task is None:
        return ApiResponse(code=404, message=f"SZZ 任务不存在：{task_id}")
    return ApiResponse(data=task)


@router.get("/szz/runs", summary="SZZ 最近运行历史")
def get_szz_runs(
    projectId: int = Query(..., gt=0),
    limit: int = Query(10, ge=1, le=web_store.RUN_HISTORY_LIMIT),
) -> ApiResponse:
    return ApiResponse(data={
        "projectId": projectId,
        "runs": web_store.load_run_history(projectId, limit=limit),
    })


@router.get("/szz/candidates", summary="读取 SZZ 候选与 blame 证据")
def get_szz_candidates(
    projectId: int,
    confidence: str = "ALL",
    decision: str = "ALL",
    keyword: str = "",
    page: int = Query(1, ge=1),
    pageSize: int = Query(web_store.DEFAULT_PAGE_SIZE, ge=1, le=PAGE_SIZE_CEILING),
    evidenceLimit: int = Query(web_store.MAX_EVIDENCE_PER_CANDIDATE,
                                ge=1,
                                description="单候选证据条数，超过 200 自动截断"),
) -> ApiResponse:
    confidence = (confidence or "ALL").upper()
    decision = (decision or "ALL").upper()
    if confidence not in ("ALL", *CONFIDENCE_LEVELS):
        return ApiResponse(code=400, message="confidence 取值非法")
    if decision not in ("ALL", "ACCEPT", "REJECT", "UNREVIEWED"):
        return ApiResponse(code=400, message="decision 取值非法")

    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM project WHERE id = %s AND is_deleted = 0",
                (projectId,),
            )
            if cur.fetchone() is None:
                return ApiResponse(code=404, message=f"项目不存在：id={projectId}")
    finally:
        conn.close()

    data = web_store.load_candidates(
        projectId, confidence=confidence, decision=decision, keyword=keyword,
        evidence_limit=evidenceLimit, page=page, page_size=pageSize,
    )
    if data is None:
        return ApiResponse(
            code=404,
            message="该项目尚未运行 SZZ，请先在「缺陷标注」页发起分析",
        )
    return ApiResponse(data=data)


@router.post("/szz/apply", summary="保存审核决策 / 写回 SZZ 标签")
def apply_szz_decisions(req: SzzApplyRequest) -> ApiResponse:
    items = [d.model_dump() for d in req.decisions]
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM project WHERE id = %s AND is_deleted = 0",
                (req.projectId,),
            )
            if cur.fetchone() is None:
                return ApiResponse(code=404,
                                   message=f"项目不存在：id={req.projectId}")

        try:
            if req.mode == "review":
                # dry-run：保存决策并试算，不写任何标签
                web_store.save_decisions(req.projectId, items)
                plan = web_store.classify_decisions(conn, req.projectId, items)
                return ApiResponse(data={
                    "projectId": req.projectId,
                    "mode": "review",
                    "accepted": plan["accepted"],
                    "rejected": plan["rejected"],
                    "wouldWrite": plan["wouldWrite"],
                    "skipped": plan["skipped"],
                    "errors": plan["errors"],
                    "labelStats": web_store.label_stats(conn, req.projectId),
                })

            result = web_store.apply_decisions(conn, req.projectId, items)
            return ApiResponse(data={
                "projectId": req.projectId,
                "mode": "apply",
                "accepted": result["accepted"],
                "rejected": result["rejected"],
                "applied": result["applied"],
                "skipped": result["skipped"],
                "errors": result["errors"],
                "labelStats": web_store.label_stats(conn, req.projectId),
            })
        except ValueError as e:
            # save_decisions：决策提交不属于当前候选 / 取值非法
            return ApiResponse(code=400, message=f"审核决策无效：{e}")
    finally:
        conn.close()


@router.get("/labels/stats", summary="标签计数与来源分布（可按项目）")
def get_label_stats(projectId: Optional[int] = None) -> ApiResponse:
    conn = connect_db()
    try:
        return ApiResponse(data=web_store.label_stats(conn, projectId))
    finally:
        conn.close()
