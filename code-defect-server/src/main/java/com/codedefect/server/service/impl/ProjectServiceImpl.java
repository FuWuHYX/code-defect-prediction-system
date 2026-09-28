package com.codedefect.server.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.codedefect.server.common.PageResult;
import com.codedefect.server.dto.ProjectCreateDTO;
import com.codedefect.server.dto.ProjectUpdateDTO;
import com.codedefect.server.entity.Project;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.service.ProjectService;
import com.codedefect.server.vo.ProjectVO;
import lombok.RequiredArgsConstructor;
import org.springframework.beans.BeanUtils;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.util.List;
import java.util.regex.Pattern;

/**
 * 项目管理 Service 实现
 */
@Service
@RequiredArgsConstructor
public class ProjectServiceImpl implements ProjectService {

    private final ProjectMapper projectMapper;

    /** projectKey 安全白名单：字母 / 数字 / - / _（与 RepositorySyncServiceImpl 保持一致） */
    private static final Pattern SAFE_KEY_PATTERN = Pattern.compile("^[A-Za-z0-9_-]+$");

    @Override
    public PageResult<ProjectVO> page(Integer page, Integer size, String keyword, String status, String language) {
        // 分页参数兜底：默认第 1 页，每页 10 条（单页最大 500 由分页插件限制）
        int pageNum = page == null || page < 1 ? 1 : page;
        int pageSize = size == null || size < 1 ? 10 : size;

        LambdaQueryWrapper<Project> wrapper = new LambdaQueryWrapper<>();
        if (StringUtils.hasText(keyword)) {
            wrapper.and(w -> w.like(Project::getProjectName, keyword)
                    .or()
                    .like(Project::getProjectKey, keyword));
        }
        if (StringUtils.hasText(status)) {
            wrapper.eq(Project::getStatus, status);
        }
        if (StringUtils.hasText(language)) {
            wrapper.eq(Project::getLanguage, language);
        }
        wrapper.orderByDesc(Project::getCreateTime);

        Page<Project> projectPage = projectMapper.selectPage(new Page<>(pageNum, pageSize), wrapper);

        List<ProjectVO> voList = projectPage.getRecords().stream()
                .map(this::toVO)
                .toList();

        Page<ProjectVO> voPage = new Page<>(projectPage.getCurrent(), projectPage.getSize(), projectPage.getTotal());
        voPage.setRecords(voList);
        voPage.setPages(projectPage.getPages());
        return PageResult.of(voPage);
    }

    @Override
    public ProjectVO getById(Long id) {
        return toVO(getExistingProject(id));
    }

    @Override
    public Long create(ProjectCreateDTO dto) {
        validateProjectKey(dto.getProjectKey());
        // projectKey 唯一性校验（数据库层亦有唯一索引兜底）
        Long count = projectMapper.selectCount(new LambdaQueryWrapper<Project>()
                .eq(Project::getProjectKey, dto.getProjectKey()));
        if (count != null && count > 0) {
            throw new BusinessException("项目标识已存在：" + dto.getProjectKey());
        }

        Project project = new Project();
        BeanUtils.copyProperties(dto, project);
        // 默认值
        project.setRepositoryProvider(
                StringUtils.hasText(dto.getRepositoryProvider()) ? dto.getRepositoryProvider() : "GIT");
        project.setDefaultBranch(
                StringUtils.hasText(dto.getDefaultBranch()) ? dto.getDefaultBranch() : "main");
        project.setSyncStatus("NOT_SYNC");
        project.setStatus("CREATED");

        projectMapper.insert(project);
        return project.getId();
    }

    @Override
    public void update(Long id, ProjectUpdateDTO dto) {
        Project existing = getExistingProject(id);
        validateProjectKey(dto.getProjectKey());

        // projectKey 若被修改，需保证唯一
        if (!existing.getProjectKey().equals(dto.getProjectKey())) {
            Long count = projectMapper.selectCount(new LambdaQueryWrapper<Project>()
                    .eq(Project::getProjectKey, dto.getProjectKey())
                    .ne(Project::getId, id));
            if (count != null && count > 0) {
                throw new BusinessException("项目标识已存在：" + dto.getProjectKey());
            }
        }

        Project project = new Project();
        BeanUtils.copyProperties(dto, project);
        project.setId(id);
        if (!StringUtils.hasText(project.getRepositoryProvider())) {
            project.setRepositoryProvider("GIT");
        }
        // 状态/同步状态不允许通过编辑接口修改
        projectMapper.updateById(project);
    }

    @Override
    public void delete(Long id) {
        // 存在性校验，逻辑删除由 @TableLogic 自动转换为 UPDATE is_deleted = 1
        getExistingProject(id);
        projectMapper.deleteById(id);
    }

    /**
     * projectKey 格式前置校验：避免建项目时带入非法字符，
     * 到同步阶段才报「无法作为本地仓库目录名」。
     */
    private void validateProjectKey(String projectKey) {
        if (!StringUtils.hasText(projectKey)) {
            throw new BusinessException(400, "项目标识不能为空");
        }
        if (!SAFE_KEY_PATTERN.matcher(projectKey).matches()) {
            throw new BusinessException(400,
                    "项目标识仅允许字母、数字、下划线和中划线：" + projectKey);
        }
    }

    /**
     * 查询项目，不存在（含已逻辑删除）则抛业务异常。
     */
    private Project getExistingProject(Long id) {
        if (id == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        Project project = projectMapper.selectById(id);
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }
        return project;
    }

    /**
     * 实体转 VO
     */
    private ProjectVO toVO(Project project) {
        ProjectVO vo = new ProjectVO();
        BeanUtils.copyProperties(project, vo);
        return vo;
    }
}
