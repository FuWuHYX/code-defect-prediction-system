package com.codedefect.server.controller;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.common.Result;
import com.codedefect.server.dto.ProjectCreateDTO;
import com.codedefect.server.dto.ProjectUpdateDTO;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.scan.ScanOperator;
import com.codedefect.server.scan.ScanService;
import com.codedefect.server.scan.ScanTriggerVO;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.OperationLogService;
import com.codedefect.server.service.ProjectService;
import com.codedefect.server.service.RepositorySyncService;
import com.codedefect.server.vo.ProjectVO;
import com.codedefect.server.vo.RepositorySyncVO;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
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

import java.time.LocalDateTime;

/**
 * 项目管理接口
 * 路径前缀 /api/projects，与前端 Vite 代理保持一致。
 */
@Slf4j
@RestController
@RequestMapping("/api/projects")
@RequiredArgsConstructor
@Validated
public class ProjectController {

    private final ProjectService projectService;
    private final RepositorySyncService repositorySyncService;
    private final ScanService scanService;
    private final OperationLogService operationLogService;
    private final DataScopeService dataScopeService;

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
    @com.codedefect.server.audit.OperationLog(operation = "PROJECT_SYNC", module = "PROJECT", bizIdParam = "id")
    @PostMapping("/{id}/sync")
    public Result<RepositorySyncVO> syncRepository(
            @PathVariable @NotNull(message = "项目ID不能为空") Long id) {
        // 仅 ADMIN 或项目创建人可同步自己的仓库（不存在 → 404，非本人 → 403）
        dataScopeService.requireProjectAccess(id);
        return Result.success(repositorySyncService.sync(id));
    }

    /**
     * 项目级自动扫描（异步）：同步仓库 → 增量解析 Commit → 对未预测 Commit 补预测。
     * 立即返回 AUTO_SCAN 任务概要，前端凭 taskId 订阅 SSE 进度；
     * 终态审计（含 inserted/predicted 计数）由 ScanService 统一落库，
     * 触发被拒绝（未同步 / 已有任务运行）时在此补一条 FAIL 审计。
     */
    @PostMapping("/{id}/scan")
    public Result<ScanTriggerVO> scanProject(
            @PathVariable @NotNull(message = "项目ID不能为空") Long id,
            HttpServletRequest httpRequest) {
        // 归属校验必须先于异步任务提交：非项目创建人（USER）直接 403
        dataScopeService.requireProjectAccess(id);
        ScanOperator operator = ScanController.buildOperator(httpRequest);
        long start = System.currentTimeMillis();
        try {
            return Result.success(scanService.triggerProjectScan(id, operator));
        } catch (BusinessException e) {
            recordScanRejected(operator, id, e.getMessage(), httpRequest, start);
            throw e;
        }
    }

    private void recordScanRejected(ScanOperator operator, Long projectId, String reason,
                                    HttpServletRequest httpRequest, long start) {
        try {
            SysOperationLog entity = new SysOperationLog();
            entity.setUserId(operator.userId());
            entity.setUsername(operator.username());
            entity.setOperation("MANUAL_SCAN");
            entity.setModule("SCAN");
            entity.setProjectId(projectId);
            entity.setRequestMethod("POST");
            entity.setRequestUri(httpRequest.getRequestURI());
            entity.setResultStatus("FAIL");
            entity.setErrorMsg(reason);
            entity.setIp(operator.ip());
            entity.setUserAgent(operator.userAgent());
            entity.setCostMs(System.currentTimeMillis() - start);
            entity.setOperationTime(LocalDateTime.now());
            operationLogService.record(entity);
        } catch (Exception e) {
            log.warn("项目扫描拒绝审计落库失败 projectId={} reason={}", projectId, e.getMessage());
        }
    }
}
