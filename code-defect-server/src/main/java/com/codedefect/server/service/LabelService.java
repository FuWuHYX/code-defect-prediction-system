package com.codedefect.server.service;

import java.util.List;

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
     *
     * <p>数据隔离：结果必须限定在当前用户可见项目范围内，避免普通用户
     * 通过统计接口窥探全系统标签分布。ADMIN 传 {@code null} 表示全量。</p>
     *
     * @param visibleProjectIds 可见项目 ID 集合；{@code null}=全量（ADMIN），
     *                          空集合=无任何可见数据（返回全零统计）
     */
    LabelStatsVO stats(List<Long> visibleProjectIds);

    /**
     * 清理临时测试标签：将 defect_label 非空且 label_source 为空的
     * 记录置回 defect_label=NULL。不覆盖任何 MANUAL/DATASET/SZZ 标签。
     *
     * <p>破坏性批量操作，仅限 ADMIN 调用（Controller 层已收口），故为全局清理。</p>
     *
     * @return 清理的记录数
     */
    int cleanupTemporary();
}
