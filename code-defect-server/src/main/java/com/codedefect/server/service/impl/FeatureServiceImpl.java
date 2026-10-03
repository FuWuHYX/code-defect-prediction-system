package com.codedefect.server.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.codedefect.server.client.EngineFeatureClient;
import com.codedefect.server.client.EngineFeatureClient.EngineBehaviorFeatures;
import com.codedefect.server.client.EngineFeatureClient.EngineCodeFeatures;
import com.codedefect.server.client.EngineFeatureClient.EngineFeatureException;
import com.codedefect.server.client.EngineFeatureClient.EngineFeatureResult;
import com.codedefect.server.dto.FeatureExtractDTO;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.FeatureData;
import com.codedefect.server.entity.Project;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.FeatureDataMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.service.FeatureService;
import com.codedefect.server.vo.ChangeBehaviorFeatureVO;
import com.codedefect.server.vo.CodeFeatureVO;
import com.codedefect.server.vo.FeatureVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.util.StringUtils;

/**
 * Commit 特征提取与查询 Service 实现。
 *
 * 幂等：feature_data 存在唯一约束 uk_feature_commit_version(commit_id, feature_version)，
 * 重复提取时在事务内执行「存在则更新、不存在则新增」，绝不产生重复版本数据。
 *
 * Engine 调用放在事务外（避免长耗时占用数据库连接）；引擎失败直接抛业务异常，
 * 不会写入半成品 feature_data。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class FeatureServiceImpl implements FeatureService {

    /** 当前特征版本，后续算法变更升级 v2/v3，保证实验数据可复现 */
    public static final String DEFAULT_FEATURE_VERSION = "v1";

    private final ProjectMapper projectMapper;
    private final CommitInfoMapper commitInfoMapper;
    private final FeatureDataMapper featureDataMapper;
    private final EngineFeatureClient engineFeatureClient;
    private final TransactionTemplate transactionTemplate;

    @Override
    public FeatureVO extract(Long commitId, String featureVersion) {
        String version = StringUtils.hasText(featureVersion) ? featureVersion : DEFAULT_FEATURE_VERSION;

        CommitInfo commit = getExistingCommit(commitId);
        Project project = projectMapper.selectById(commit.getProjectId());
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }
        if (!StringUtils.hasText(project.getLocalPath())) {
            throw new BusinessException(400, "项目尚未同步仓库，请先执行「同步仓库」后再提取特征");
        }
        if (!StringUtils.hasText(commit.getCommitHash())) {
            throw new BusinessException(400, "Commit Hash 为空，无法提取特征");
        }

        log.info("开始提取 Commit 特征 commitId={} projectId={} version={}", commitId, project.getId(), version);

        // 事务外调用 Engine：失败不触碰数据库
        EngineFeatureResult result;
        try {
            result = engineFeatureClient.extract(new FeatureExtractDTO(
                    project.getId(), commitId, project.getLocalPath(),
                    commit.getCommitHash(), version));
        } catch (EngineFeatureException e) {
            log.warn("Commit 特征提取失败 commitId={} reason={}", commitId, e.getMessage());
            throw new BusinessException("特征提取失败：" + e.getMessage());
        }

        checkConsistency(commit, result);

        Long savedId = transactionTemplate.execute(status -> upsertFeatureData(commitId, version, result));

        log.info("Commit 特征保存成功 commitId={} featureVersion={} featureDataId={}",
                commitId, version, savedId);

        return getByCommit(commitId, version);
    }

    @Override
    public FeatureVO getByCommit(Long commitId, String featureVersion) {
        if (commitId == null) {
            throw new BusinessException(400, "Commit ID不能为空");
        }
        String version = StringUtils.hasText(featureVersion) ? featureVersion : DEFAULT_FEATURE_VERSION;
        FeatureData data = featureDataMapper.selectOne(new LambdaQueryWrapper<FeatureData>()
                .eq(FeatureData::getCommitId, commitId)
                .eq(FeatureData::getFeatureVersion, version));
        if (data == null) {
            throw new BusinessException(404, "该 Commit 尚未生成特征（version=" + version + "）");
        }
        return toVO(data);
    }

    /**
     * 与 commit_info 已回填统计做一致性校验；明显不一致只记录 warning，
     * 不中断请求（Git 原始结果作为特征计算依据）。
     */
    private void checkConsistency(CommitInfo commit, EngineFeatureResult result) {
        EngineCodeFeatures code = result.codeFeatures();
        EngineBehaviorFeatures behavior = result.behaviorFeatures();
        if (code == null || behavior == null) {
            log.warn("Engine 返回特征节点不完整 commitId={}", commit.getId());
            return;
        }
        warnIfDifferent(commit.getId(), "la/added_lines", code.la(),
                commit.getAddedLines() == null ? null : commit.getAddedLines().doubleValue());
        warnIfDifferent(commit.getId(), "ld/deleted_lines", code.ld(),
                commit.getDeletedLines() == null ? null : commit.getDeletedLines().doubleValue());
        warnIfDifferent(commit.getId(), "nf/changed_files",
                behavior.nf() == null ? null : behavior.nf().doubleValue(),
                commit.getChangedFiles() == null ? null : commit.getChangedFiles().doubleValue());
    }

    private void warnIfDifferent(Long commitId, String metric, Double engineValue, Double dbValue) {
        if (engineValue == null || dbValue == null) {
            return;
        }
        if (Math.abs(engineValue - dbValue) > 1e-6) {
            log.warn("特征一致性校验差异 commitId={} {}: engine={} commit_info={}",
                    commitId, metric, engineValue, dbValue);
        }
    }

    /**
     * 存在则更新、不存在则新增（同事务）。返回 feature_data 主键。
     *
     * 并发安全：手动提取与代码扫描可能对同一 (commitId, version) 并发执行，
     * 两者 selectOne 都可能查不到记录后同时 insert，后者撞唯一索引
     * uk_feature_commit_version 抛 DuplicateKeyException。此处捕获后重查已被
     * 并发事务写入的行并转为 update（get-or-create 收敛），避免把唯一键
     * 冲突以 500 暴露给前端。本方法运行在编程式事务回调内，异常被
     * 捕获后不传播，事务不会被标记回滚；MySQL/InnoDB 语句级冲突不影响
     * 后续语句在同一事务内继续执行。
     */
    private Long upsertFeatureData(Long commitId, String version, EngineFeatureResult result) {
        EngineCodeFeatures code = result.codeFeatures() == null
                ? new EngineCodeFeatures(0d, 0d, 0d, 0d, 0) : result.codeFeatures();
        EngineBehaviorFeatures b = result.behaviorFeatures() == null
                ? new EngineBehaviorFeatures(0, 0, 0, 0d, 0, 0d, 0, 0d, 0d, 0d)
                : result.behaviorFeatures();

        FeatureData existing = findFeatureData(commitId, version);
        if (existing != null) {
            applyValues(existing, code, b);
            featureDataMapper.updateById(existing);
            return existing.getId();
        }

        FeatureData data = new FeatureData();
        data.setCommitId(commitId);
        data.setFeatureVersion(version);
        applyValues(data, code, b);
        try {
            featureDataMapper.insert(data);
            return data.getId();
        } catch (DuplicateKeyException e) {
            // 并发：另一请求/扫描已插入同 (commitId, version)，重查后更新收敛
            log.warn("特征数据并发插入冲突，转为更新 commitId={} version={}", commitId, version);
            FeatureData concurrent = findFeatureData(commitId, version);
            if (concurrent == null) {
                // 极端情况：冲突后仍查不到（如被逻辑删除），抛出由上层统一处理
                throw e;
            }
            applyValues(concurrent, code, b);
            featureDataMapper.updateById(concurrent);
            return concurrent.getId();
        }
    }

    private FeatureData findFeatureData(Long commitId, String version) {
        return featureDataMapper.selectOne(new LambdaQueryWrapper<FeatureData>()
                .eq(FeatureData::getCommitId, commitId)
                .eq(FeatureData::getFeatureVersion, version));
    }

    private void applyValues(FeatureData data, EngineCodeFeatures code, EngineBehaviorFeatures b) {
        data.setLa(code.la());
        data.setLd(code.ld());
        data.setLtLoc(code.lt());
        data.setComplexity(code.complexity());
        data.setMethodCount(code.methodCount());

        data.setNf(b.nf());
        data.setNd(b.nd());
        data.setNs(b.ns());
        data.setEntropy(b.entropy());
        data.setNuc(b.nuc());
        data.setAge(b.age());
        data.setNdev(b.ndev());
        data.setExp(b.exp());
        data.setRexp(b.rexp());
        data.setSexp(b.sexp());
        // 本阶段不写扩展特征与完整内容
        data.setExtraFeatures(null);
    }

    private CommitInfo getExistingCommit(Long commitId) {
        if (commitId == null) {
            throw new BusinessException(400, "Commit ID不能为空");
        }
        CommitInfo commit = commitInfoMapper.selectById(commitId);
        if (commit == null) {
            throw new BusinessException(404, "Commit 不存在或已被删除");
        }
        return commit;
    }

    private FeatureVO toVO(FeatureData data) {
        FeatureVO vo = new FeatureVO();
        vo.setId(data.getId());
        vo.setCommitId(data.getCommitId());
        vo.setFeatureVersion(data.getFeatureVersion());
        vo.setExtraFeatures(data.getExtraFeatures());
        vo.setCreateTime(data.getCreateTime());
        vo.setUpdateTime(data.getUpdateTime());

        CodeFeatureVO codeVO = new CodeFeatureVO();
        codeVO.setLa(data.getLa());
        codeVO.setLd(data.getLd());
        codeVO.setLt(data.getLtLoc());
        codeVO.setComplexity(data.getComplexity());
        codeVO.setMethodCount(data.getMethodCount());
        vo.setCodeFeatures(codeVO);

        ChangeBehaviorFeatureVO behaviorVO = new ChangeBehaviorFeatureVO();
        behaviorVO.setNf(data.getNf());
        behaviorVO.setNd(data.getNd());
        behaviorVO.setNs(data.getNs());
        behaviorVO.setEntropy(data.getEntropy());
        behaviorVO.setNuc(data.getNuc());
        behaviorVO.setAge(data.getAge());
        behaviorVO.setNdev(data.getNdev());
        behaviorVO.setExp(data.getExp());
        behaviorVO.setRexp(data.getRexp());
        behaviorVO.setSexp(data.getSexp());
        vo.setChangeBehaviorFeatures(behaviorVO);
        return vo;
    }
}
