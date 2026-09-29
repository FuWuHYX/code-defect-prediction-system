package com.codedefect.server.controller;

import com.codedefect.server.common.Result;
import com.codedefect.server.service.ServiceLauncherService;
import com.codedefect.server.service.ServiceLauncherService.OperationOutcome;
import com.codedefect.server.service.ServiceLauncherService.ServiceSnapshot;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 服务编排接口（仅 ADMIN）：页面上的「服务启动中心」。
 *
 * - GET  /api/system/services/status            两个核心服务运行状态
 * - POST /api/system/services/spring-boot/start 启动 Spring Boot（幂等）
 * - POST /api/system/services/spring-boot/restart
 * - POST /api/system/services/spring-boot/stop  停止 Spring Boot（运行中返回引导提示）
 * - POST /api/system/services/fast-api/start    启动 AI Engine（幂等）
 * - POST /api/system/services/fast-api/restart
 * - POST /api/system/services/fast-api/stop     停止 AI Engine
 * - GET  /api/system/services/fast-api/logs     托管进程运行日志快照
 *
 * 启动为长耗时操作（内部轮询等待端口就绪，最长 30s），
 * 前端调用时需放宽 Axios 超时。
 */
@RestController
@RequestMapping("/api/system/services")
@RequiredArgsConstructor
public class ServiceLauncherController {

    private final ServiceLauncherService serviceLauncherService;

    /** 查询 Spring Boot / FastAPI 运行状态 */
    @GetMapping("/status")
    public Result<ServiceSnapshot> status() {
        return Result.success(serviceLauncherService.status());
    }

    /** 启动 Spring Boot Backend（已运行时幂等返回） */
    @PostMapping("/spring-boot/start")
    public Result<OperationOutcome> startSpringBoot() {
        return Result.success(serviceLauncherService.startSpringBoot());
    }

    /** 重启 Spring Boot Backend（运行中返回引导提示，不做自我终止） */
    @PostMapping("/spring-boot/restart")
    public Result<OperationOutcome> restartSpringBoot() {
        return Result.success(serviceLauncherService.restartSpringBoot());
    }

    /** 启动 AI Engine / FastAPI（已运行时幂等返回） */
    @PostMapping("/fast-api/start")
    public Result<OperationOutcome> startFastApi() {
        return Result.success(serviceLauncherService.startFastApi());
    }

    /** 重启 AI Engine / FastAPI（停止旧进程后重新拉起） */
    @PostMapping("/fast-api/restart")
    public Result<OperationOutcome> restartFastApi() {
        return Result.success(serviceLauncherService.restartFastApi());
    }

    /** 停止 Spring Boot Backend（运行中返回引导提示，不做自我终止） */
    @PostMapping("/spring-boot/stop")
    public Result<OperationOutcome> stopSpringBoot() {
        return Result.success(serviceLauncherService.stopService("spring-boot"));
    }

    /** 停止 AI Engine / FastAPI（托管进程 destroy / 非托管按端口定位 taskkill） */
    @PostMapping("/fast-api/stop")
    public Result<OperationOutcome> stopFastApi() {
        return Result.success(serviceLauncherService.stopService("fast-api"));
    }

    /** AI Engine 托管进程运行日志快照（uvicorn 输出尾部，最多 100 行） */
    @GetMapping("/fast-api/logs")
    public Result<List<String>> fastApiLogs() {
        return Result.success(serviceLauncherService.engineLogsSnapshot());
    }
}
