package com.codedefect.server.vo;

import lombok.Builder;
import lombok.Data;

/**
 * Commit 解析（导入）结果摘要。
 */
@Data
@Builder
public class CommitParseVO {

    /** 项目ID */
    private Long projectId;

    /** analysis_task 任务ID */
    private Long taskId;

    /** Engine 本次返回的 Commit 总数 */
    private Integer total;

    /** 本次新入库数量 */
    private Integer inserted;

    /** 已存在而跳过的数量 */
    private Integer skipped;
}
