package com.codedefect.server.scan;

/**
 * 全量扫描批次概要（异步执行，立即返回）。
 *
 * @param batchNo       批次编号（日志与审计可追溯）
 * @param projectCount  本次纳入扫描的已同步项目数
 * @param triggerSource 触发来源 MANUAL / SCHEDULED
 * @param message       可读说明
 */
public record ScanBatchVO(String batchNo,
                          int projectCount,
                          String triggerSource,
                          String message) {
}
