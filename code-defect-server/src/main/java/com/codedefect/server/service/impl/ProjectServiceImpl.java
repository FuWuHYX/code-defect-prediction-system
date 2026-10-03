package com.codedefect.server.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.codedefect.server.common.PageResult;
import com.codedefect.server.dto.ProjectCreateDTO;
import com.codedefect.server.dto.ProjectUpdateDTO;
import com.codedefect.server.entity.Project;
import com.codedefect.server.entity.SysUser;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.mapper.SysUserMapper;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.service.ProjectService;
import com.codedefect.server.vo.ProjectVO;
import lombok.RequiredArgsConstructor;
import org.springframework.beans.BeanUtils;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

/**
 * 项目管理 Service 实现。
 *
 * <p>数据权限：ADMIN 可见/可操作全部项目；USER 仅可见/可操作自己创建的项目。
 * 隔离规则统一由 {@link DataScopeService} 收口，本类只做业务校验与字段填充。</p>
 */
@Service
@RequiredArgsConstructor
public class ProjectServiceImpl implements ProjectService {

    private final ProjectMapper projectMapper;
    private final SysUserMapper sysUserMapper;
    private final DataScopeService dataScopeService;

    /** projectKey 安全白名单：字母 / 数字 / - / _（与 RepositorySyncServiceImpl 保持一致） */
    private static final Pattern SAFE_KEY_PATTERN = Pattern.compile("^[A-Za-z0-9_-]+$");

    @Override
    public PageResult<ProjectVO> page(Integer page, Integer size, String keyword, String status, String language) {
        // 分页参数兜底：默认第 1 页，每页 10 条（单页最大 500 由分页插件限制）
        int pageNum = page == null || page < 1 ? 1 : page;
        int pageSize = size == null || size < 1 ? 10 : size;

        LoginUser currentUser = dataScopeService.currentUser();
        List<Long> visibleProjectIds = dataScopeService.visibleProjectIds(currentUser);

        LambdaQueryWrapper<Project> wrapper = new LambdaQueryWrapper<>();
        // USER：强制只看自己的项目（visibleProjectIds 为 null 表示 ADMIN 不加约束）
        if (visibleProjectIds != null) {
            if (visibleProjectIds.isEmpty()) {
                return PageResult.empty();
            }
            wrapper.in(Project::getId, visibleProjectIds);
        }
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

        Map<Long, String> creatorNames = loadCreatorNames(projectPage.getRecords());
        List<ProjectVO> voList = projectPage.getRecords().stream()
                .map(project -> toVO(project, creatorNames))
                .toList();

        Page<ProjectVO> voPage = new Page<>(projectPage.getCurrent(), projectPage.getSize(), projectPage.getTotal());
        voPage.setRecords(voList);
        voPage.setPages(projectPage.getPages());
        return PageResult.of(voPage);
    }

    @Override
    public ProjectVO getById(Long id) {
        // 不存在 404 / 非本人项目（USER）403 由 DataScopeService 统一判定
        Project project = dataScopeService.requireProjectAccess(id);
        return toVO(project, loadCreatorNames(List.of(project)));
    }

    @Override
    public Long create(ProjectCreateDTO dto) {
        validateProjectKey(dto.getProjectKey());
        // projectKey 唯一性校验（数据库层亦有唯一索引兜底）
        Long count = projectMapper.selectCount(new LambdaQueryWrapper<Project>()
                .eq(Project::getProjectKey, dto.getProjectKey()));
        if (count != null && count > 0) {
            throw new BusinessException(409, "项目标识已存在：" + dto.getProjectKey());
        }

        Project project = new Project();
        BeanUtils.copyProperties(dto, project);
        // 项目归属：当前登录用户即创建人（ADMIN 建立的项目同样挂在其名下）
        project.setCreatedBy(dataScopeService.currentUser().getUserId());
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
        // 仅 ADMIN 或项目创建人可修改
        Project existing = dataScopeService.requireProjectAccess(id);
        validateProjectKey(dto.getProjectKey());

        // projectKey 若被修改，需保证唯一
        if (!existing.getProjectKey().equals(dto.getProjectKey())) {
            Long count = projectMapper.selectCount(new LambdaQueryWrapper<Project>()
                    .eq(Project::getProjectKey, dto.getProjectKey())
                    .ne(Project::getId, id));
            if (count != null && count > 0) {
                throw new BusinessException(409, "项目标识已存在：" + dto.getProjectKey());
            }
        }

        Project project = new Project();
        BeanUtils.copyProperties(dto, project);
        project.setId(id);
        // 归属人不允许通过编辑接口变更，保持原创建人
        project.setCreatedBy(existing.getCreatedBy());
        if (!StringUtils.hasText(project.getRepositoryProvider())) {
            project.setRepositoryProvider("GIT");
        }
        // 状态/同步状态不允许通过编辑接口修改
        projectMapper.updateById(project);
    }

    @Override
    public void delete(Long id) {
        // 仅 ADMIN 或项目创建人可删除；存在性由 requireProjectAccess 保证，
        // 逻辑删除由 @TableLogic 自动转换为 UPDATE is_deleted = 1
        dataScopeService.requireProjectAccess(id);
        projectMapper.deleteById(id);
    }

    /**
     * 批量回填创建人名称（一次 IN 查询，避免 N+1）；created_by 为空的历史/系统项目不补名。
     */
    private Map<Long, String> loadCreatorNames(List<Project> projects) {
        List<Long> userIds = projects.stream()
                .map(Project::getCreatedBy)
                .filter(java.util.Objects::nonNull)
                .distinct()
                .toList();
        if (userIds.isEmpty()) {
            return Map.of();
        }
        return sysUserMapper.selectBatchIds(userIds).stream()
                .collect(Collectors.toMap(SysUser::getId, SysUser::getUsername, (a, b) -> a));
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
     * 实体转 VO（附创建人名称）。
     */
    private ProjectVO toVO(Project project, Map<Long, String> creatorNames) {
        ProjectVO vo = new ProjectVO();
        BeanUtils.copyProperties(project, vo);
        if (project.getCreatedBy() != null) {
            vo.setCreatorName(creatorNames.get(project.getCreatedBy()));
        }
        return vo;
    }
}
