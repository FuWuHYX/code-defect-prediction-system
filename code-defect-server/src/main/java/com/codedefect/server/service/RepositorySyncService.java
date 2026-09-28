package com.codedefect.server.service;

import com.codedefect.server.vo.RepositorySyncVO;

/**
 * Git 仓库同步 Service。
 */
public interface RepositorySyncService {

    /**
     * 同步指定项目的 Git 仓库（首次 Clone，再次 Pull）。
     *
     * @param projectId 项目ID
     * @return 同步结果
     */
    RepositorySyncVO sync(Long projectId);
}
