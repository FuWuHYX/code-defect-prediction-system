package com.codedefect.server.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.codedefect.server.common.PageResult;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.Project;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.service.CommitQueryService;
import com.codedefect.server.vo.CommitVO;
import lombok.RequiredArgsConstructor;
import org.springframework.beans.BeanUtils;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.util.List;

/**
 * Commit 查询 Service 实现。
 */
@Service
@RequiredArgsConstructor
public class CommitQueryServiceImpl implements CommitQueryService {

    private final ProjectMapper projectMapper;
    private final CommitInfoMapper commitInfoMapper;

    @Override
    public PageResult<CommitVO> page(Long projectId, Integer page, Integer size,
                                     String keyword, String author, String riskLevel) {
        if (projectId == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        Project project = projectMapper.selectById(projectId);
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }

        int pageNum = page == null || page < 1 ? 1 : page;
        int pageSize = size == null || size < 1 ? 20 : size;

        LambdaQueryWrapper<CommitInfo> wrapper = new LambdaQueryWrapper<>();
        wrapper.eq(CommitInfo::getProjectId, projectId);
        if (StringUtils.hasText(keyword)) {
            // 同时匹配完整 Hash 与提交信息
            wrapper.and(w -> w.like(CommitInfo::getCommitHash, keyword)
                    .or()
                    .like(CommitInfo::getCommitMessage, keyword));
        }
        if (StringUtils.hasText(author)) {
            wrapper.like(CommitInfo::getAuthorName, author);
        }
        if (StringUtils.hasText(riskLevel)) {
            wrapper.eq(CommitInfo::getRiskLevel, riskLevel);
        }
        wrapper.orderByDesc(CommitInfo::getCommitTime);

        Page<CommitInfo> commitPage = commitInfoMapper.selectPage(new Page<>(pageNum, pageSize), wrapper);

        List<CommitVO> voList = commitPage.getRecords().stream()
                .map(this::toVO)
                .toList();

        Page<CommitVO> voPage = new Page<>(commitPage.getCurrent(), commitPage.getSize(), commitPage.getTotal());
        voPage.setRecords(voList);
        voPage.setPages(commitPage.getPages());
        return PageResult.of(voPage);
    }

    private CommitVO toVO(CommitInfo entity) {
        CommitVO vo = new CommitVO();
        BeanUtils.copyProperties(entity, vo);
        return vo;
    }
}
