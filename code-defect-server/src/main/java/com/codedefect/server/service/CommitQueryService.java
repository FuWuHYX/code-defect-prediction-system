package com.codedefect.server.service;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.vo.CommitVO;

/**
 * Commit 查询 Service。
 */
public interface CommitQueryService {

    /**
     * 分页查询项目 Commit 列表，按 commit_time 倒序。
     *
     * @param projectId 项目ID
     * @param page      页码（从 1 开始）
     * @param size      每页条数
     * @param keyword   匹配 commitHash 或 commitMessage
     * @param author    匹配 authorName
     * @param riskLevel 风险等级精确匹配
     */
    PageResult<CommitVO> page(Long projectId, Integer page, Integer size,
                              String keyword, String author, String riskLevel);
}
