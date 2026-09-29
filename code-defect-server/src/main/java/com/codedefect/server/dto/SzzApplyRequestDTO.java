package com.codedefect.server.dto;

import java.util.List;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Size;

/**
 * SZZ 审核决策保存 / 写回请求。
 *
 * @param projectId 项目 ID（Service 层做 DataScope 归属校验）
 * @param mode      review=仅保存审核结果并试算（不写标签）；apply=写回 defect_label=1 / SZZ
 * @param decisions 人工审核明细，decision 仅允许 ACCEPT / REJECT；单次最多 500 条
 */
public record SzzApplyRequestDTO(
        Long projectId,
        String mode,
        @Valid
        @Size(max = 500, message = "单次最多提交 500 条审核决策")
        List<SzzDecisionDTO> decisions) {

    /**
     * 单个候选的人工审核结果。
     *
     * @param commitId 被标记为缺陷诱导提交的 commit_info.id
     * @param decision ACCEPT=接受（apply 时写正样本）/ REJECT=驳回（永不写）
     * @param note     审核备注（可选，最长 500 字）
     */
    public record SzzDecisionDTO(Long commitId, String decision,
            @Size(max = 500, message = "审核备注最长 500 字") String note) {
    }
}
