package com.codedefect.server.vo;

import java.util.Map;

/**
 * 标签治理统计视图。
 *
 * temporary：defect_label 非空但 label_source 为空的临时测试标签数，
 * 不参与训练，可通过清理接口置回 NULL。
 */
public record LabelStatsVO(
        Long total,
        Long labeled,
        Long unlabeled,
        Long positive,
        Long negative,
        Long temporary,
        Map<String, Long> bySource) {
}
