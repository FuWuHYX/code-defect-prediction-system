package com.codedefect.server.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.codedefect.server.client.EngineDiffClient;
import com.codedefect.server.client.EngineDiffClient.EngineDiffException;
import com.codedefect.server.client.EngineDiffClient.EngineDiffFile;
import com.codedefect.server.client.EngineDiffClient.EngineDiffResult;
import com.codedefect.server.dto.CommitDiffRequestDTO;
import com.codedefect.server.entity.CommitFile;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.Project;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitFileMapper;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.service.CommitDiffService;
import com.codedefect.server.vo.CommitDiffVO;
import com.codedefect.server.vo.CommitFileDetailVO;
import com.codedefect.server.vo.CommitFileVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.BeanUtils;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.List;

/**
 * Commit 代码变更解析与查询 Service 实现。
 *
 * 幂等保证：同一 Commit 重复解析时，在【同一事务】内先按 commit_id 删除
 * 旧的 commit_file，再批量插入最新明细，最后回填 commit_info 统计；
 * 中途失败整体回滚，不会出现旧数据删掉、新数据插一半的中间状态。
 *
 * 本阶段不修改 defect_label / risk_level / analyzed。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class CommitDiffServiceImpl implements CommitDiffService {

    private final ProjectMapper projectMapper;
    private final CommitInfoMapper commitInfoMapper;
    private final CommitFileMapper commitFileMapper;
    private final EngineDiffClient engineDiffClient;
    private final TransactionTemplate transactionTemplate;

    @Override
    public CommitDiffVO parseCommitDiff(Long commitId) {
        CommitInfo commit = getExistingCommit(commitId);
        Project project = projectMapper.selectById(commit.getProjectId());
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }
        if (!StringUtils.hasText(project.getLocalPath())) {
            throw new BusinessException(400, "项目尚未同步仓库，请先执行「同步仓库」后再解析代码变更");
        }

        // HTTP 调用放在事务外，避免长耗时占用数据库连接
        EngineDiffResult result;
        try {
            result = engineDiffClient.parseDiff(
                    new CommitDiffRequestDTO(project.getLocalPath(), commit.getCommitHash()));
        } catch (EngineDiffException e) {
            throw new BusinessException("代码变更解析失败：" + e.getMessage());
        }

        List<EngineDiffFile> files = result.safeFiles();

        // 删旧 → 插新 → 回填统计，全部在同一事务内，失败整体回滚
        transactionTemplate.executeWithoutResult(status -> {
            commitFileMapper.delete(new LambdaQueryWrapper<CommitFile>()
                    .eq(CommitFile::getCommitId, commitId));

            LocalDateTime now = LocalDateTime.now();
            for (EngineDiffFile file : files) {
                commitFileMapper.insert(toEntity(commitId, file, now));
            }

            // 仅更新三个统计字段，MyBatis-Plus 默认忽略 null 字段，
            // defect_label / label_source / risk_level / analyzed 均保持不变
            CommitInfo stats = new CommitInfo();
            stats.setId(commitId);
            stats.setAddedLines(safeInt(result.addedLines()));
            stats.setDeletedLines(safeInt(result.deletedLines()));
            stats.setChangedFiles(safeInt(result.changedFiles()));
            commitInfoMapper.updateById(stats);
        });

        log.info("Commit 代码变更解析完成 commitId={} files={} +{} -{}",
                commitId, result.changedFiles(), result.addedLines(), result.deletedLines());

        return getCommitDetail(commitId);
    }

    @Override
    public CommitDiffVO getCommitDetail(Long commitId) {
        CommitInfo commit = getExistingCommit(commitId);

        List<CommitFile> files = commitFileMapper.selectList(new LambdaQueryWrapper<CommitFile>()
                .eq(CommitFile::getCommitId, commitId)
                .orderByAsc(CommitFile::getId));

        CommitDiffVO vo = new CommitDiffVO();
        BeanUtils.copyProperties(commit, vo);
        vo.setFiles(files.stream().map(this::toListVO).toList());
        return vo;
    }

    @Override
    public CommitFileDetailVO getCommitFileDetail(Long fileId) {
        if (fileId == null) {
            throw new BusinessException(400, "文件ID不能为空");
        }
        CommitFile file = commitFileMapper.selectById(fileId);
        if (file == null) {
            throw new BusinessException(404, "修改文件记录不存在");
        }
        CommitFileDetailVO vo = new CommitFileDetailVO();
        BeanUtils.copyProperties(file, vo);
        return vo;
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

    private CommitFile toEntity(Long commitId, EngineDiffFile file, LocalDateTime now) {
        CommitFile entity = new CommitFile();
        entity.setCommitId(commitId);
        entity.setOldFilePath(file.oldFilePath());
        entity.setNewFilePath(file.newFilePath());
        entity.setFileName(file.fileName());
        entity.setFileExtension(file.fileExtension());
        entity.setChangeType(StringUtils.hasText(file.changeType()) ? file.changeType() : "MODIFY");
        entity.setAddedLines(safeInt(file.addedLines()));
        entity.setDeletedLines(safeInt(file.deletedLines()));
        // 本阶段不保存完整源码内容，保持 null；二进制文件 diffText 同样为 null
        entity.setOldContent(null);
        entity.setNewContent(null);
        entity.setDiffText(file.diffText());
        entity.setCreateTime(now);
        return entity;
    }

    private CommitFileVO toListVO(CommitFile entity) {
        CommitFileVO vo = new CommitFileVO();
        BeanUtils.copyProperties(entity, vo);
        return vo;
    }

    private int safeInt(Integer value) {
        return value == null ? 0 : value;
    }
}
