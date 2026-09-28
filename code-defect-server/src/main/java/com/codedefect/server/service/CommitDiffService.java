package com.codedefect.server.service;

import com.codedefect.server.vo.CommitDiffVO;
import com.codedefect.server.vo.CommitFileDetailVO;

/**
 * Commit 代码变更（Git Diff）解析与查询 Service。
 *
 * 链路：校验项目仓库 → 调 FastAPI Engine 解析 Diff →
 * 事务内「删除旧 commit_file → 插入新明细 → 回填 commit_info 统计」。
 */
public interface CommitDiffService {

    /**
     * 解析单个 Commit 的修改文件与 Git Diff 并入库（幂等，可重复执行）。
     *
     * @param commitId commit_info 主键 ID
     * @return 解析后的 Commit 详情（统计 + 文件列表）
     */
    CommitDiffVO parseCommitDiff(Long commitId);

    /**
     * 查询 Commit 详情：基本信息 + 变更统计 + 修改文件列表（不含 diffText）。
     */
    CommitDiffVO getCommitDetail(Long commitId);

    /**
     * 查询单个修改文件详情（含 diffText）。
     */
    CommitFileDetailVO getCommitFileDetail(Long fileId);
}
