package com.codedefect.server.service;

import com.codedefect.server.vo.CommitParseVO;

import java.util.function.BiConsumer;

/**
 * Commit 历史解析与入库 Service。
 */
public interface CommitImportService {

    /**
     * 调用 Engine 读取项目仓库 Commit 历史并批量入库（已存在自动跳过）。
     * 本方法自建 FULL_ANALYSIS 分析任务并维护任务状态。
     *
     * @param projectId 项目ID
     * @return 导入摘要（总数 / 新增 / 跳过）
     */
    CommitParseVO parse(Long projectId);

    /**
     * 增量导入最近 Commit（供自动扫描编排复用）：与 {@link #parse(Long)} 使用同一套
     * Engine 调用与唯一键去重逻辑，但<strong>不创建分析任务</strong>，
     * 任务状态由调用方（自动扫描）按 SYNC→PARSE→PREDICT 阶段统一维护。
     *
     * @param projectId    项目ID（必须已同步本地仓库）
     * @param progressSink 阶段进度回调（percent 0~100, message 可读说明），可为 null
     * @return 导入摘要（fetched / inserted / skipped）
     */
    CommitImportSummary importRecent(Long projectId, BiConsumer<Integer, String> progressSink);

    /**
     * 增量导入摘要。
     *
     * @param fetched  Engine 本次返回的 Commit 总数
     * @param inserted 实际新入库数量
     * @param skipped  已存在而跳过的数量
     */
    record CommitImportSummary(int fetched, int inserted, int skipped) {
    }
}
