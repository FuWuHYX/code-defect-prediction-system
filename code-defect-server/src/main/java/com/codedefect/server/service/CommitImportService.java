package com.codedefect.server.service;

import com.codedefect.server.vo.CommitParseVO;

/**
 * Commit 历史解析与入库 Service。
 */
public interface CommitImportService {

    /**
     * 调用 Engine 读取项目仓库 Commit 历史并批量入库（已存在自动跳过）。
     *
     * @param projectId 项目ID
     * @return 导入摘要（总数 / 新增 / 跳过）
     */
    CommitParseVO parse(Long projectId);
}
