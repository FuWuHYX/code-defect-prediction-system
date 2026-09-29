package com.codedefect.server.controller;

import com.codedefect.server.common.Result;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.scan.ScanBatchVO;
import com.codedefect.server.scan.ScanOperator;
import com.codedefect.server.scan.ScanService;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.security.SecurityUtils;
import com.codedefect.server.security.WebClientInfo;
import com.codedefect.server.service.OperationLogService;
import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.time.LocalDateTime;

/**
 * 自动扫描手动触发接口（ADMIN）。
 *
 * <p>
 * POST /api/scan/run 立即对全部已同步项目异步执行
 * 「同步仓库 → 增量解析 Commit → 补预测」；项目级触发见
 * POST /api/projects/{id}/scan（ProjectController）。
 * </p>
 *
 * <p>
 * 扫描为异步长任务，完成 / 失败审计由 ScanService 在终态统一记录；
 * 触发被拒绝（如已有批次运行）时在请求线程补一条 FAIL 审计。
 * </p>
 */
@Slf4j
@RestController
@RequestMapping("/api/scan")
@RequiredArgsConstructor
public class ScanController {

    private final ScanService scanService;
    private final OperationLogService operationLogService;

    @PostMapping("/run")
    public Result<ScanBatchVO> runAll(HttpServletRequest httpRequest) {
        ScanOperator operator = buildOperator(httpRequest);
        long start = System.currentTimeMillis();
        try {
            return Result.success(scanService.triggerScanAll(operator));
        } catch (BusinessException e) {
            recordRejected(operator, e.getMessage(), httpRequest, start);
            throw e;
        }
    }

    /**
     * 从当前登录态与请求构造异步任务所需操作者上下文（项目级扫描入口共用）。
     */
    public static ScanOperator buildOperator(HttpServletRequest httpRequest) {
        LoginUser user = SecurityUtils.getCurrentUser();
        WebClientInfo client = WebClientInfo.from(httpRequest);
        return new ScanOperator(user.getUserId(), user.getUsername(),
                client.ip(), client.userAgent(), ScanOperator.SOURCE_MANUAL);
    }

    /**
     * 触发被拒（参数 / 状态冲突）时同步落一条 FAIL 审计，保证管理操作可追溯。
     */
    private void recordRejected(ScanOperator operator, String reason,
            HttpServletRequest httpRequest, long start) {
        try {
            SysOperationLog entity = new SysOperationLog();
            entity.setUserId(operator.userId());
            entity.setUsername(operator.username());
            entity.setOperation("MANUAL_SCAN");
            entity.setModule("SCAN");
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
            log.warn("扫描拒绝审计落库失败 reason={}", e.getMessage());
        }
    }
}
