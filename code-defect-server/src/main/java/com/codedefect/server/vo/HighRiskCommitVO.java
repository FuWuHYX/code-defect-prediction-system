package com.codedefect.server.vo;

import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 最近高风险 Commit 视图对象（默认 Fusion 模型 + SUCCESS + HIGH）。
 * 字段由 DashboardMapper 注解 SQL 的列别名直接映射（map-underscore-to-camel-case 对别名同样生效）。
 */
@Data
public class HighRiskCommitVO {

    private Long commitId;

    private String shortHash;

    private String commitMessage;

    private LocalDateTime commitTime;

    private String projectName;

    private BigDecimal defectProbability;

    private String riskLevel;
}
