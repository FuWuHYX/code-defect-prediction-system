package com.codedefect.server.controller;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.codedefect.server.common.Result;
import com.codedefect.server.entity.AnalysisTask;
import com.codedefect.server.entity.Project;
import com.codedefect.server.entity.SysUser;
import com.codedefect.server.mapper.AnalysisTaskMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.mapper.SysUserMapper;
import com.codedefect.server.scan.TaskProgressBus;
import com.codedefect.server.scan.TaskSnapshot;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.security.JwtUtil;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.vo.AnalysisTaskVO;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.jsonwebtoken.Claims;
import jakarta.annotation.PreDestroy;
import jakarta.servlet.http.HttpServletResponse;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.MediaType;
import org.springframework.util.StringUtils;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;

/**
 * 分析任务接口：任务详情 / 最近任务列表（轮询降级）与 SSE 实时进度订阅。
 *
 * <p>SSE 端点 {@code GET /api/analysis-tasks/{id}/events?token=} 在 SecurityConfig
 * 白名单内（EventSource 无法自定义 Authorization 头），Token 由本控制器手工校验：
 * 无 Token / 非法 Token / 用户不存在或被禁用 → 401；Token 不落任何日志。</p>
 */
@Slf4j
@RestController
@RequestMapping("/api/analysis-tasks")
public class AnalysisTaskController {

    /** SSE 连接最长保持 30 分钟，配合心跳保活 */
    private static final long EMITTER_TIMEOUT_MS = 30 * 60 * 1000L;

    /** 心跳间隔 25 秒（小于常见代理 30~60 秒的空闲断连阈值） */
    private static final long HEARTBEAT_INTERVAL_SECONDS = 25;

    /** 最近任务列表默认 / 最大条数 */
    private static final int DEFAULT_LIMIT = 20;
    private static final int MAX_LIMIT = 100;

    private static final Integer USER_STATUS_ENABLED = 1;

    private final AnalysisTaskMapper analysisTaskMapper;
    private final ProjectMapper projectMapper;
    private final SysUserMapper sysUserMapper;
    private final TaskProgressBus progressBus;
    private final JwtUtil jwtUtil;
    private final ObjectMapper objectMapper;
    private final DataScopeService dataScopeService;

    /** 心跳调度线程池（守护线程，JVM 退出不阻塞） */
    private final ScheduledExecutorService heartbeatExecutor =
            Executors.newScheduledThreadPool(1, runnable -> {
                Thread thread = new Thread(runnable, "task-sse-heartbeat");
                thread.setDaemon(true);
                return thread;
            });

    public AnalysisTaskController(AnalysisTaskMapper analysisTaskMapper,
                                  ProjectMapper projectMapper,
                                  SysUserMapper sysUserMapper,
                                  TaskProgressBus progressBus,
                                  JwtUtil jwtUtil,
                                  ObjectMapper objectMapper,
                                  DataScopeService dataScopeService) {
        this.analysisTaskMapper = analysisTaskMapper;
        this.projectMapper = projectMapper;
        this.sysUserMapper = sysUserMapper;
        this.progressBus = progressBus;
        this.jwtUtil = jwtUtil;
        this.objectMapper = objectMapper;
        this.dataScopeService = dataScopeService;
    }

    /**
     * 查询任务详情（登录即可访问；SSE 不可用时的轮询降级通道）。
     * 数据范围：ADMIN 全部任务；USER 仅自己项目下的任务（404 不存在 / 403 越权）。
     */
    @GetMapping("/{id}")
    public Result<AnalysisTaskVO> getById(@PathVariable Long id) {
        AnalysisTask task = analysisTaskMapper.selectById(id);
        if (task == null) {
            return Result.fail(404, "任务不存在");
        }
        dataScopeService.requireProjectAccess(task.getProjectId());
        return Result.success(toVO(task));
    }

    /**
     * 查询最近分析任务（可按项目过滤），按创建时间倒序。
     * 数据范围：ADMIN 全部；USER 仅自己项目（projectId 非本人时 403）。
     */
    @GetMapping
    public Result<List<AnalysisTaskVO>> recent(
            @RequestParam(required = false) Long projectId,
            @RequestParam(required = false) Integer limit) {
        int safeLimit = limit == null ? DEFAULT_LIMIT : Math.max(1, Math.min(MAX_LIMIT, limit));

        List<Long> visibleProjectIds = dataScopeService.visibleProjectIds();
        if (projectId != null) {
            // 指定项目时必须显式校验（ADMIN 全过；USER 非本人 → 403）
            dataScopeService.requireProjectAccess(projectId);
        } else if (visibleProjectIds != null && visibleProjectIds.isEmpty()) {
            // USER 且自己没有任何项目：直接返回空，避免无意义查询
            return Result.success(List.of());
        }

        LambdaQueryWrapper<AnalysisTask> wrapper = new LambdaQueryWrapper<AnalysisTask>()
                .orderByDesc(AnalysisTask::getCreateTime)
                .last("LIMIT " + safeLimit);
        if (projectId != null) {
            wrapper.eq(AnalysisTask::getProjectId, projectId);
        } else if (visibleProjectIds != null) {
            // USER 未指定项目：限定在自己的项目集合内
            wrapper.in(AnalysisTask::getProjectId, visibleProjectIds);
        }
        List<AnalysisTask> tasks = analysisTaskMapper.selectList(wrapper);
        return Result.success(tasks.stream().map(this::toVO).toList());
    }

    /**
     * SSE 订阅任务进度。
     * 事件约定：snapshot（连接建立快照）/ progress（进度更新）/ complete（终态）/ heartbeat（心跳）。
     */
    @GetMapping(value = "/{id}/events", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter subscribe(@PathVariable Long id,
                                @RequestParam(value = "token", required = false) String token,
                                HttpServletResponse response) throws IOException {
        // SSE 白名单路径无 SecurityContext：手工校验 Token 并还原登录身份
        LoginUser loginUser = authenticate(token);
        if (loginUser == null) {
            writeError(response, HttpServletResponse.SC_UNAUTHORIZED, 401, "未登录或登录状态已失效");
            return null;
        }
        AnalysisTask task = analysisTaskMapper.selectById(id);
        if (task == null) {
            writeError(response, HttpServletResponse.SC_NOT_FOUND, 404, "任务不存在");
            return null;
        }
        // 数据隔离：USER 只能订阅自己项目下任务的进度，越权返回 403
        Project taskProject = task.getProjectId() == null
                ? null : projectMapper.selectById(task.getProjectId());
        if (taskProject == null) {
            writeError(response, HttpServletResponse.SC_NOT_FOUND, 404, "任务所属项目不存在");
            return null;
        }
        if (!LoginUser.ROLE_ADMIN.equals(loginUser.getRole())
                && !loginUser.getUserId().equals(taskProject.getCreatedBy())) {
            writeError(response, HttpServletResponse.SC_FORBIDDEN, 403, "无权限访问该任务");
            return null;
        }

        SseEmitter emitter = new SseEmitter(EMITTER_TIMEOUT_MS);
        Map<Long, ScheduledFuture<?>> holder = new ConcurrentHashMap<>();

        // 订阅进度总线：progress 实时推送，终态推 complete 后关闭连接
        Runnable unsubscribe = progressBus.subscribe(id, snapshot -> sendSnapshot(emitter, snapshot, () -> {
            cancelHeartbeat(holder, id);
        }));

        // 连接建立先推一次数据库快照（总线补发后仍以数据库为准，保证不丢阶段）
        sendEvent(emitter, "snapshot", TaskSnapshot.from(task));

        // 已处于终态：直接结束，不挂连接
        if (TaskSnapshot.isTerminal(task.getTaskStatus())) {
            sendEvent(emitter, "complete", TaskSnapshot.from(task));
            emitter.complete();
            unsubscribe.run();
            return emitter;
        }

        ScheduledFuture<?> heartbeatFuture = heartbeatExecutor.scheduleAtFixedRate(() -> {
            try {
                emitter.send(SseEmitter.event().name("heartbeat").data("{}", MediaType.APPLICATION_JSON));
            } catch (Exception e) {
                log.debug("SSE 心跳发送失败 taskId={} reason={}", id, e.getMessage());
            }
        }, HEARTBEAT_INTERVAL_SECONDS, HEARTBEAT_INTERVAL_SECONDS, TimeUnit.SECONDS);
        holder.put(id, heartbeatFuture);

        emitter.onCompletion(() -> {
            unsubscribe.run();
            cancelHeartbeat(holder, id);
        });
        emitter.onTimeout(() -> {
            unsubscribe.run();
            emitter.complete();
        });
        emitter.onError(ex -> {
            unsubscribe.run();
            cancelHeartbeat(holder, id);
        });

        return emitter;
    }

    /**
     * 推送进度快照；终态快照发 complete 并正常关闭连接。
     */
    private void sendSnapshot(SseEmitter emitter, TaskSnapshot snapshot, Runnable onTerminal) {
        if (snapshot.terminal()) {
            sendEvent(emitter, "complete", snapshot);
            try {
                emitter.complete();
            } catch (Exception ignored) {
                // 连接可能已关闭
            }
            onTerminal.run();
        } else {
            sendEvent(emitter, "progress", snapshot);
        }
    }

    private void sendEvent(SseEmitter emitter, String eventName, Object payload) {
        try {
            String json = objectMapper.writeValueAsString(payload);
            emitter.send(SseEmitter.event()
                    .name(eventName)
                    .data(json, MediaType.APPLICATION_JSON));
        } catch (Exception e) {
            log.debug("SSE 事件发送失败 event={} reason={}", eventName, e.getMessage());
            throw new IllegalStateException("SSE send failed", e);
        }
    }

    private void cancelHeartbeat(Map<Long, ScheduledFuture<?>> holder, Long taskId) {
        ScheduledFuture<?> future = holder.remove(taskId);
        if (future != null) {
            future.cancel(false);
        }
    }

    /**
     * 手工校验 query token：签名合法且用户真实存在、未删除、未禁用（口径同 JwtAuthFilter）。
     * 通过则返回还原后的登录身份（含 userId/username/role），否则返回 null。
     */
    private LoginUser authenticate(String token) {
        if (!StringUtils.hasText(token)) {
            return null;
        }
        Claims claims = jwtUtil.parseToken(token.trim());
        if (claims == null) {
            return null;
        }
        Long userId = jwtUtil.getUserId(claims);
        if (userId == null) {
            return null;
        }
        SysUser user = sysUserMapper.selectById(userId);
        if (user == null || !USER_STATUS_ENABLED.equals(user.getStatus())) {
            return null;
        }
        return new LoginUser(user.getId(), user.getUsername(), jwtUtil.getRole(claims));
    }

    private void writeError(HttpServletResponse response, int httpStatus, int code, String message)
            throws IOException {
        response.setStatus(httpStatus);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        response.setCharacterEncoding("UTF-8");
        response.getWriter().write("{\"code\":" + code + ",\"message\":\"" + message + "\",\"data\":null}");
    }

    private AnalysisTaskVO toVO(AnalysisTask task) {
        AnalysisTaskVO vo = new AnalysisTaskVO();
        vo.setId(task.getId());
        vo.setProjectId(task.getProjectId());
        vo.setCreatedBy(task.getCreatedBy());
        vo.setTaskNo(task.getTaskNo());
        vo.setTaskType(task.getTaskType());
        vo.setTaskStatus(task.getTaskStatus());
        vo.setProgress(task.getProgress());
        vo.setTotalCommits(task.getTotalCommits());
        vo.setProcessedCommits(task.getProcessedCommits());
        vo.setSuccessCommits(task.getSuccessCommits());
        vo.setFailedCommits(task.getFailedCommits());
        vo.setCurrentStage(task.getCurrentStage());
        vo.setErrorMessage(task.getErrorMessage());
        vo.setStartTime(task.getStartTime());
        vo.setEndTime(task.getEndTime());
        vo.setCreateTime(task.getCreateTime());
        vo.setUpdateTime(task.getUpdateTime());
        vo.setCreatorName(task.getCreatedBy() == null ? "system" : resolveUserName(task.getCreatedBy()));
        Project project = task.getProjectId() == null ? null : projectMapper.selectById(task.getProjectId());
        if (project != null) {
            vo.setProjectName(project.getProjectName());
        }
        return vo;
    }

    private String resolveUserName(Long userId) {
        SysUser user = sysUserMapper.selectById(userId);
        return user == null ? null : user.getUsername();
    }

    @PreDestroy
    public void shutdown() {
        heartbeatExecutor.shutdownNow();
    }
}
