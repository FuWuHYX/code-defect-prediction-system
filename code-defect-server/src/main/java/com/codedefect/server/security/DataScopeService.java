package com.codedefect.server.security;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.codedefect.server.entity.CommitFile;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.Project;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitFileMapper;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

import java.util.Collections;
import java.util.List;

/**
 * 数据权限范围服务（系统唯一的数据隔离收口点）。
 *
 * <p>规则：
 * <ul>
 *   <li>ADMIN：全量数据，可访问任意项目及其下属 Commit / 预测 / 解释 / 任务；</li>
 *   <li>USER：仅能访问自己创建（project.created_by = 当前用户）的项目，
 *       Commit / 预测等数据跟随所属项目判定；</li>
 *   <li>历史 / 系统数据（created_by 为 NULL）仅 ADMIN 可见。</li>
 * </ul>
 *
 * <p>注意：定时扫描等系统内部线程没有 SecurityContext，不能调用本服务；
 * 其合法性由「定时任务本身」与「手动触发入口的 ADMIN/项目所有者校验」保证。
 */
@Service
@RequiredArgsConstructor
public class DataScopeService {

    private final ProjectMapper projectMapper;
    private final CommitInfoMapper commitInfoMapper;
    private final CommitFileMapper commitFileMapper;

    /**
     * 当前登录用户；仅在受保护接口调用链中使用。
     */
    public LoginUser currentUser() {
        return SecurityUtils.getCurrentUser();
    }

    /**
     * 当前用户是否管理员。
     */
    public boolean isAdmin() {
        return SecurityUtils.isAdmin();
    }

    /**
     * 可见项目 ID 集合：
     * ADMIN 返回 null 表示「不做范围过滤」（全量）；
     * USER 返回自己的项目 ID 列表（可能为空列表，即看不到任何数据）。
     */
    public List<Long> visibleProjectIds() {
        return visibleProjectIds(currentUser());
    }

    /**
     * 同 {@link #visibleProjectIds()}，使用显式用户（供 SSE 手工 Token 校验等无 SecurityContext 场景）。
     */
    public List<Long> visibleProjectIds(LoginUser user) {
        if (user == null) {
            return Collections.emptyList();
        }
        if (LoginUser.ROLE_ADMIN.equals(user.getRole())) {
            return null;
        }
        return projectMapper.selectList(new LambdaQueryWrapper<Project>()
                        .select(Project::getId)
                        .eq(Project::getCreatedBy, user.getUserId()))
                .stream()
                .map(Project::getId)
                .toList();
    }

    /**
     * 校验当前用户可访问该项目，返回项目实体；不存在抛 404，无权访问抛 403。
     */
    public Project requireProjectAccess(Long projectId) {
        if (projectId == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        Project project = projectMapper.selectById(projectId);
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }
        requireProjectAccess(project, currentUser());
        return project;
    }

    /**
     * 显式用户视角的项目访问校验（SSE 等场景）。
     */
    public void requireProjectAccess(Long projectId, LoginUser user) {
        Project project = projectId == null ? null : projectMapper.selectById(projectId);
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }
        requireProjectAccess(project, user);
    }

    /**
     * 校验当前用户可访问某 Commit（跟随其所属项目），返回 Commit 实体。
     */
    public CommitInfo requireCommitAccess(Long commitId) {
        if (commitId == null) {
            throw new BusinessException(400, "Commit ID不能为空");
        }
        CommitInfo commit = commitInfoMapper.selectById(commitId);
        if (commit == null) {
            throw new BusinessException(404, "Commit 不存在或已被删除");
        }
        requireProjectAccess(commit.getProjectId());
        return commit;
    }

    /**
     * 校验当前用户可访问某个修改文件记录（commit_file → commit → project 三级跟随）。
     */
    public CommitFile requireCommitFileAccess(Long commitFileId) {
        if (commitFileId == null) {
            throw new BusinessException(400, "文件记录ID不能为空");
        }
        CommitFile commitFile = commitFileMapper.selectById(commitFileId);
        if (commitFile == null) {
            throw new BusinessException(404, "文件记录不存在或已被删除");
        }
        requireCommitAccess(commitFile.getCommitId());
        return commitFile;
    }

    /**
     * 判定显式用户是否可访问项目：ADMIN 全量；USER 必须是项目创建人。
     */
    public void requireProjectAccess(Project project, LoginUser user) {
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }
        if (user == null) {
            throw new BusinessException(403, "无权限访问该项目数据");
        }
        if (LoginUser.ROLE_ADMIN.equals(user.getRole())) {
            return;
        }
        if (!user.getUserId().equals(project.getCreatedBy())) {
            throw new BusinessException(403, "无权访问该项目数据");
        }
    }
}
