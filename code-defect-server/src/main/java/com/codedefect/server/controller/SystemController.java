package com.codedefect.server.controller;

import com.codedefect.server.client.EngineClient;
import com.codedefect.server.client.EngineClient.EngineHealth;
import com.codedefect.server.common.Result;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 系统级接口：后端服务自身及外部依赖（AI 引擎）状态。
 */
@RestController
@RequestMapping("/api/system")
@RequiredArgsConstructor
public class SystemController {

    /** 后端服务名 */
    private static final String SERVER_SERVICE_NAME = "code-defect-server";

    /** 引擎不可用时的业务状态码（服务不可用） */
    private static final int CODE_ENGINE_UNAVAILABLE = 503;

    private static final String MESSAGE_ENGINE_UNAVAILABLE = "AI engine unavailable";

    private final EngineClient engineClient;

    /**
     * Spring Boot 后端自身健康检查。
     * 只验证服务进程正常运行，不访问数据库等外部依赖。
     */
    @GetMapping("/health")
    public Result<ServiceStatus> health() {
        return Result.success(new ServiceStatus(SERVER_SERVICE_NAME, "UP"));
    }

    /**
     * 查询 Python AI 引擎健康状态。
     * 引擎正常：code=200 / status=UP；引擎不可达：code=503 / status=DOWN。
     */
    @GetMapping("/engine-health")
    public Result<EngineHealth> engineHealth() {
        EngineHealth health = engineClient.checkHealth();
        if (health.isUp()) {
            return Result.success(health);
        }
        return new Result<>(CODE_ENGINE_UNAVAILABLE, MESSAGE_ENGINE_UNAVAILABLE, health);
    }

    /**
     * 服务状态数据：{"service": "...", "status": "UP"}
     */
    public record ServiceStatus(String service, String status) {
    }
}
