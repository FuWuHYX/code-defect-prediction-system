package com.codedefect.server.scan;

/**
 * 自动扫描编排服务：同步仓库 → 增量解析 Commit → 对未预测 Commit 补预测。
 *
 * <p>三种触发方式：</p>
 * <ul>
 *   <li>定时调度：{@link #runScheduledScanAll()}，由条件装配的调度器在每日 02:00 调用；</li>
 *   <li>手动全量：{@link #triggerScanAll(ScanOperator)}，ADMIN 接口 POST /api/scan/run；</li>
 *   <li>手动单项目：{@link #triggerProjectScan(Long, ScanOperator)}，
 *       ADMIN 接口 POST /api/projects/{id}/scan。</li>
 * </ul>
 *
 * <p>任务异步执行，触发方法在完成防重入校验、创建 AUTO_SCAN 任务后立即返回；
 * 进度经 {@link TaskProgressBus} 推送，终态写操作审计日志。</p>
 */
public interface ScanService {

    /**
     * 定时全量扫描（系统触发，created_by=null）。
     * 若已有一批全量扫描在执行则本次跳过，不抛异常。
     */
    void runScheduledScanAll();

    /**
     * 手动触发全量扫描：对全部已同步项目逐项目执行，项目间失败隔离。
     *
     * @param operator 触发者上下文
     * @return 批次概要
     */
    ScanBatchVO triggerScanAll(ScanOperator operator);

    /**
     * 手动触发单项目扫描。
     *
     * @param projectId 项目ID
     * @param operator  触发者上下文
     * @return 任务概要（含 taskId，供 SSE 订阅）
     */
    ScanTriggerVO triggerProjectScan(Long projectId, ScanOperator operator);
}
