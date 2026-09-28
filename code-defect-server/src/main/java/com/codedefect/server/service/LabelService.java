package com.codedefect.server.service;

import com.codedefect.server.vo.LabelStatsVO;

/**
 * 标签治理 Service：标签分布统计 + 临时标签清理。
 *
 * 约定：label_source ∈ {MANUAL, DATASET, SZZ} 为有效标注来源；
 * defect_label 非空但 label_source 为空视为临时测试标签。
 */
public interface LabelService {

    /**
     * 统计 Commit 总数、各 defect_label 数量、各 label_source 数量与临时标签数。
     */
    LabelStatsVO stats();

    /**
     * 清理临时测试标签：将 defect_label 非空且 label_source 为空的
     * 记录置回 defect_label=NULL。不覆盖任何 MANUAL/DATASET/SZZ 标签。
     *
     * @return 清理的记录数
     */
    int cleanupTemporary();
}
