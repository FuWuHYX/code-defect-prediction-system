package com.codedefect.server.service;

import com.codedefect.server.vo.FeatureVO;

/**
 * Commit 特征提取与查询 Service。
 *
 * 链路：校验 commit/project/localPath → 调 FastAPI Engine 提取
 * 代码特征 + 变更行为特征 → 事务内按 (commit_id, feature_version)
 * upsert 到 feature_data（幂等，重复提取不产生重复数据）。
 */
public interface FeatureService {

    /**
     * 提取（或重新提取）单个 Commit 的特征并入库。
     *
     * @param commitId       commit_info 主键
     * @param featureVersion 特征版本，null 时默认 v1
     * @return 入库后的特征详情
     */
    FeatureVO extract(Long commitId, String featureVersion);

    /**
     * 查询 Commit 指定版本的已生成特征；不存在抛 404 业务异常。
     */
    FeatureVO getByCommit(Long commitId, String featureVersion);
}
