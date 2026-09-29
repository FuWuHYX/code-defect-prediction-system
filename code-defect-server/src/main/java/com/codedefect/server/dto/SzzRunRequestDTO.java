package com.codedefect.server.dto;

/**
 * SZZ 缺陷标注分析启动请求（项目详情「缺陷标注」页发起）。
 *
 * @param projectId     项目 ID（必传，Service 层做 DataScope 归属校验）
 * @param limit         最多处理的 Bug-fix Commit 数，null 表示全量
 * @param minConfidence 候选最低置信度 LOW / MEDIUM / HIGH
 * @param since         起始日期 yyyy-MM-dd（含），可空
 * @param until         截止日期 yyyy-MM-dd（含），可空
 * @param forceRefresh  是否忽略引擎侧 git diff/blame 缓存
 */
public record SzzRunRequestDTO(
        Long projectId,
        Integer limit,
        String minConfidence,
        String since,
        String until,
        Boolean forceRefresh) {
}
