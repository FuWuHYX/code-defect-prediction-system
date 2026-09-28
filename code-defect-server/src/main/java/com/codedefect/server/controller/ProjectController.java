package com.codedefect.server.controller;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.common.Result;
import com.codedefect.server.dto.ProjectCreateDTO;
import com.codedefect.server.dto.ProjectUpdateDTO;
import com.codedefect.server.service.ProjectService;
import com.codedefect.server.service.RepositorySyncService;
import com.codedefect.server.vo.ProjectVO;
import com.codedefect.server.vo.RepositorySyncVO;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import lombok.RequiredArgsConstructor;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 项目管理接口
 * 路径前缀 /api/projects，与前端 Vite 代理保持一致。
 */
@RestController
@RequestMapping("/api/projects")
@RequiredArgsConstructor
@Validated
public class ProjectController {

    private final ProjectService projectService;
    private final RepositorySyncService repositorySyncService;

    /**
     * 分页查询项目列表
     */
    @GetMapping
    public Result<PageResult<ProjectVO>> page(
            @RequestParam(defaultValue = "1") Integer page,
            @RequestParam(defaultValue = "10") Integer size,
            @RequestParam(required = false) String keyword,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) String language) {
        return Result.success(projectService.page(page, size, keyword, status, language));
    }

    /**
     * 查询项目详情
     */
    @GetMapping("/{id}")
    public Result<ProjectVO> getById(@PathVariable @NotNull(message = "项目ID不能为空") Long id) {
        return Result.success(projectService.getById(id));
    }

    /**
     * 新增项目
     */
    @PostMapping
    public Result<Long> create(@Valid @RequestBody ProjectCreateDTO dto) {
        return Result.success(projectService.create(dto));
    }

    /**
     * 修改项目
     */
    @PutMapping("/{id}")
    public Result<Void> update(
            @PathVariable @NotNull(message = "项目ID不能为空") Long id,
            @Valid @RequestBody ProjectUpdateDTO dto) {
        projectService.update(id, dto);
        return Result.success();
    }

    /**
     * 删除项目（逻辑删除）
     */
    @DeleteMapping("/{id}")
    public Result<Void> delete(@PathVariable @NotNull(message = "项目ID不能为空") Long id) {
        projectService.delete(id);
        return Result.success();
    }

    /**
     * 同步 Git 仓库（首次 Clone，再次 Pull）。
     * 同步过程经 FastAPI Engine + GitPython 完成，状态落 project / analysis_task。
     */
    @PostMapping("/{id}/sync")
    public Result<RepositorySyncVO> syncRepository(
            @PathVariable @NotNull(message = "项目ID不能为空") Long id) {
        return Result.success(repositorySyncService.sync(id));
    }
}
