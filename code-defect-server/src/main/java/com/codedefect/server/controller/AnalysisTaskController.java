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
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.security.SecurityUtils;
import com.codedefect.server.vo.AnalysisTaskVO;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PreDestroy;
import jakarta.servlet.http.HttpServletResponse;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.MediaType;
import org.springframework.util.StringUtils;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

/**
 * 分析任务接口：任务详情 / 最近任务列表（轮询降级）与 SSE 实时进度订阅。
 *
 * <p>SSE 鉴权：EventSource 无法自定义请求头，故先用正常 JWT 鉴权调用
 * {@code POST /api/analysis-tasks/{id}/events-ticket} 换取一次性短时效票据，
 * SSE 端点 {@code GET /api/analysis-tasks/{id}/events?ticket=} 在 SecurityConfig
 * 白名单内，由本控制器手工校验票据：无票据 / 非法 / 过期 / 已使用 → 401。
 * JWT 绝不出现在 URL（避免落访问日志），票据一次性且 60 秒失效。</p>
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

    /** SSE 一次性订阅票据有效期（秒）：短时效 + 取即失效，泄露也无可利用价值 */
    private static final long TICKET_TTL_SECONDS = 60;

    private static final Integer USER_STATUS_ENABLED = 1;

    private final AnalysisTaskMapper analysisTaskMapper;
    private final ProjectMapper projectMapper;
    private final SysUserMapper sysUserMapper;
    private final TaskProgressBus progressBus;
    private final ObjectMapper objectMapper;
    private final DataScopeService dataScopeService;

    /** 待消费的 SSE 订阅票据：ticket → 归属信息（进程内，短时效） */
    private final Map<String, EventTicket> eventTickets = new ConcurrentHashMap<>();

    /** 一次性订阅票据载荷 */
    private record EventTicket(Long taskId, Long userId, String role, long expireAt) {
    }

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
                                  ObjectMapper objectMapper,
                                  DataScopeService dataScopeService) {
        this.analysisTaskMapper = analysisTaskMapper;
        this.projectMapper = projectMapper;
        this.sysUserMapper = sysUserMapper;
        this.progressBus = progressBus;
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
        if (tasks.isEmpty()) {
            return Result.success(List.of());
        }
        // 批量预取本页涉及的项目与创建人，避免列表逐行 selectById 造成 N+1
        Map<Long, Project> projectMap = loadProjects(tasks);
        Map<Long, SysUser> userMap = loadUsers(tasks);
        return Result.success(tasks.stream()
                .map(task -> toVO(task, projectMap::get, userId -> {
                    SysUser u = userMap.get(userId);
                    return u == null ? null : u.getUsername();
                }))
                .toList());
    }

    /** 批量加载任务涉及的项目（去重、去空），返回 id → Project */
    private Map<Long, Project> loadProjects(List<AnalysisTask> tasks) {
        List<Long> projectIds = tasks.stream()
                .map(AnalysisTask::getProjectId)
                .filter(Objects::nonNull)
                .distinct()
                .toList();
        if (projectIds.isEmpty()) {
            return Map.of();
        }
        return projectMapper.selectBatchIds(projectIds).stream()
                .collect(java.util.stream.Collectors.toMap(Project::getId, p -> p));
    }

    /** 批量加载任务涉及的创建人（去重、去空），返回 id → SysUser */
    private Map<Long, SysUser> loadUsers(List<AnalysisTask> tasks) {
        List<Long> userIds = tasks.stream()
                .map(AnalysisTask::getCreatedBy)
                .filter(Objects::nonNull)
                .distinct()
                .toList();
        if (userIds.isEmpty()) {
            return Map.of();
        }
        return sysUserMapper.selectBatchIds(userIds).stream()
                .collect(java.util.stream.Collectors.toMap(SysUser::getId, u -> u));
    }

    /**
     * 换取 SSE 订阅票据（正常 JWT 鉴权接口）。
     * 前端先调用本接口拿到一次性短时效票据，再用 {@code ?ticket=} 建立 EventSource，
     * 避免 JWT 出现在 URL / 访问日志中。
     */
    @PostMapping("/{id}/events-ticket")
    public Result<Map<String, Object>> issueEventsTicket(@PathVariable Long id) {
        AnalysisTask task = analysisTaskMapper.selectById(id);
        if (task == null) {
            return Result.fail(404, "任务不存在");
        }
        // 数据归属：ADMIN 全过；USER 仅自己项目（非本人 → 403）
        dataScopeService.requireProjectAccess(task.getProjectId());
        LoginUser user = SecurityUtils.getCurrentUser();
        purgeExpiredTickets();
        String ticket = UUID.randomUUID().toString().replace("-", "");
        eventTickets.put(ticket, new EventTicket(
                id, user.getUserId(), user.getRole(),
                System.currentTimeMillis() + TICKET_TTL_SECONDS * 1000));
        return Result.success(Map.of("ticket", ticket, "expiresIn", TICKET_TTL_SECONDS));
    }

    /**
     * SSE 订阅任务进度。
     * 事件约定：snapshot（连接建立快照）/ progress（进度更新）/ complete（终态）/ heartbeat（心跳）。
     */
    @GetMapping(value = "/{id}/events", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter subscribe(@PathVariable Long id,
                                @RequestParam(value = "ticket", required = false) String ticket,
                                HttpServletResponse response) throws IOException {
        // SSE 白名单路径无 SecurityContext：手工校验一次性票据并还原登录身份
        LoginUser loginUser = consumeTicket(ticket, id);
        if (loginUser == null) {
            writeError(response, HttpServletResponse.SC_UNAUTHORIZED, 401, "订阅票据无效或已过期，请重新登录");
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
        // 幂等关闭闸门：无论「总线终态补发 / 数据库终态 / 超时 / 异常」谁先触发，退订与心跳取消都只执行一次
        AtomicBoolean closed = new AtomicBoolean(false);
        AtomicReference<ScheduledFuture<?>> heartbeatRef = new AtomicReference<>();
        AtomicReference<Runnable> unsubscribeRef = new AtomicReference<>();

        Runnable closeOnce = () -> {
            if (!closed.compareAndSet(false, true)) {
                return;
            }
            Runnable unsubscribe = unsubscribeRef.get();
            if (unsubscribe != null) {
                unsubscribe.run();
            }
            ScheduledFuture<?> future = heartbeatRef.getAndSet(null);
            if (future != null) {
                future.cancel(false);
            }
        };

        // 订阅进度总线：progress 实时推送，终态推 complete 后关闭连接
        Runnable unsubscribe = progressBus.subscribe(id,
                snapshot -> sendSnapshot(emitter, snapshot, closeOnce));
        unsubscribeRef.set(unsubscribe);

        // 连接建立先推一次数据库快照（总线补发后仍以数据库为准，保证不丢阶段）
        sendEvent(emitter, "snapshot", TaskSnapshot.from(task));

        // 已处于终态：直接结束，不挂连接
        if (TaskSnapshot.isTerminal(task.getTaskStatus())) {
            sendEvent(emitter, "complete", TaskSnapshot.from(task));
            try {
                emitter.complete();
            } catch (Exception ignored) {
                // 连接可能已关闭
            }
            closeOnce.run();
            return emitter;
        }
        // 订阅期间总线可能已补发终态并关闭连接：此时不再注册心跳，避免心跳泄漏
        if (closed.get()) {
            return emitter;
        }

        ScheduledFuture<?> heartbeatFuture = heartbeatExecutor.scheduleAtFixedRate(() -> {
            try {
                emitter.send(SseEmitter.event().name("heartbeat").data("{}", MediaType.APPLICATION_JSON));
            } catch (Exception e) {
                log.debug("SSE 心跳发送失败 taskId={} reason={}", id, e.getMessage());
            }
        }, HEARTBEAT_INTERVAL_SECONDS, HEARTBEAT_INTERVAL_SECONDS, TimeUnit.SECONDS);
        heartbeatRef.set(heartbeatFuture);
        // 注册后复查：若注册前后已被关闭，立即取消刚注册的心跳
        if (closed.get()) {
            heartbeatFuture.cancel(false);
            heartbeatRef.compareAndSet(heartbeatFuture, null);
        }

        emitter.onCompletion(closeOnce);
        emitter.onTimeout(() -> {
            closeOnce.run();
            emitter.complete();
        });
        emitter.onError(ex -> closeOnce.run());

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

    /**
     * 消费一次性订阅票据：取即失效（compareAndRemove），并校验过期、任务归属与用户状态。
     * 通过则返回还原后的登录身份，否则返回 null。
     *
     * <p>角色以数据库当前值为准，而非签发时快照的 role：票据最长 60 秒有效，
     * 若此期间用户被降级（ADMIN→USER）或禁用，订阅鉴权必须按最新身份执行，
     * 避免留下「角色快照窗口」越权。</p>
     */
    private LoginUser consumeTicket(String ticket, Long taskId) {
        if (!StringUtils.hasText(ticket)) {
            return null;
        }
        EventTicket payload = eventTickets.remove(ticket.trim());
        if (payload == null || payload.expireAt() < System.currentTimeMillis()) {
            return null;
        }
        if (!taskId.equals(payload.taskId())) {
            return null;
        }
        SysUser user = sysUserMapper.selectById(payload.userId());
        if (user == null || !USER_STATUS_ENABLED.equals(user.getStatus())) {
            return null;
        }
        // 使用实时角色，忽略票据中的 role 快照
        return new LoginUser(user.getId(), user.getUsername(), user.getRole());
    }

    /** 清理已过期票据，避免无界增长（每次签发时顺带执行）。 */
    private void purgeExpiredTickets() {
        long now = System.currentTimeMillis();
        eventTickets.entrySet().removeIf(entry -> entry.getValue().expireAt() < now);
    }

    private void writeError(HttpServletResponse response, int httpStatus, int code, String message)
            throws IOException {
        response.setStatus(httpStatus);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        response.setCharacterEncoding("UTF-8");
        response.getWriter().write("{\"code\":" + code + ",\"message\":\"" + message + "\",\"data\":null}");
    }

    private AnalysisTaskVO toVO(AnalysisTask task) {
        Project project = task.getProjectId() == null
                ? null : projectMapper.selectById(task.getProjectId());
        return toVO(task, projectId -> project, this::resolveUserName);
    }

    private AnalysisTaskVO toVO(AnalysisTask task,
                                java.util.function.Function<Long, Project> projectLoader,
                                java.util.function.Function<Long, String> userNameLoader) {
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
        vo.setCreatorName(task.getCreatedBy() == null ? "system" : userNameLoader.apply(task.getCreatedBy()));
        Project project = task.getProjectId() == null ? null : projectLoader.apply(task.getProjectId());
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
