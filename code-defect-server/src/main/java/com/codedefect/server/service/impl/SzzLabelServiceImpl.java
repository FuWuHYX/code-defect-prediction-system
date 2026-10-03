package com.codedefect.server.service.impl;

import java.util.List;
import java.util.Map;

import com.codedefect.server.client.EngineSzzClient;
import com.codedefect.server.dto.SzzApplyRequestDTO;
import com.codedefect.server.dto.SzzRunRequestDTO;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.SzzLabelService;
import com.codedefect.server.vo.SzzApplyResultVO;
import com.codedefect.server.vo.SzzStartVO;
import com.codedefect.server.vo.SzzTaskVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

/**
 * SZZ 缺陷标注服务实现：
 * 入口安全由 SecurityConfig 限定 ADMIN，本层再统一过 {@link DataScopeService}
 * 做项目归属校验（纵深防御，也是系统唯一的数据隔离收口）；
 * 具体 git diff/blame、候选聚合、标签守卫写回全部在 Engine 内部接口完成。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class SzzLabelServiceImpl implements SzzLabelService {

    private final DataScopeService dataScopeService;
    private final EngineSzzClient engineSzzClient;

    @Override
    public SzzStartVO startRun(SzzRunRequestDTO request) {
        if (request == null || request.projectId() == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        dataScopeService.requireProjectAccess(request.projectId());
        try {
            String taskId = engineSzzClient.startTask(request);
            log.info("SZZ 分析已启动 projectId={} taskId={}", request.projectId(), taskId);
            return new SzzStartVO(request.projectId(), taskId);
        } catch (EngineSzzClient.EngineSzzException e) {
            log.warn("SZZ 分析启动失败 projectId={} reason={}", request.projectId(), e.getMessage());
            throw toBusiness(e);
        }
    }

    @Override
    public SzzTaskVO getActiveTask(Long projectId) {
        if (projectId == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        requireProject(projectId);
        try {
            EngineSzzClient.EngineSzzTask task = engineSzzClient.getActiveTask(projectId);
            return task == null ? null : toTaskVO(task);
        } catch (EngineSzzClient.EngineSzzException e) {
            log.warn("SZZ 活动任务查询失败 projectId={} reason={}", projectId, e.getMessage());
            throw toBusiness(e);
        }
    }

    @Override
    public Map<String, Object> listRuns(Long projectId, int limit) {
        if (projectId == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        requireProject(projectId);
        try {
            return engineSzzClient.getRuns(projectId, limit);
        } catch (EngineSzzClient.EngineSzzException e) {
            log.warn("SZZ 运行历史查询失败 projectId={} reason={}", projectId, e.getMessage());
            throw toBusiness(e);
        }
    }

    @Override
    public SzzTaskVO getTask(String taskId) {
        if (!StringUtils.hasText(taskId)) {
            throw new BusinessException(400, "SZZ 任务 id 不能为空");
        }
        try {
            EngineSzzClient.EngineSzzTask task = engineSzzClient.getTask(taskId.trim());
            // 项目归属收口：由引擎任务携带的 projectId 反查归属，USER 越权访问返回 403
            Long projectId = extractProjectId(task);
            if (projectId != null) {
                requireProject(projectId);
            }
            return toTaskVO(task);
        } catch (EngineSzzClient.EngineSzzException e) {
            log.warn("SZZ 任务查询失败 taskId={} reason={}", taskId, e.getMessage());
            throw toBusiness(e);
        }
    }

    /** 从引擎任务快照中还原所属项目 id（stats.projectId 优先，result.projectId 兜底）。 */
    private Long extractProjectId(EngineSzzClient.EngineSzzTask task) {
        if (task == null) {
            return null;
        }
        Long fromStats = asLong(task.stats() == null ? null : task.stats().get("projectId"));
        if (fromStats != null) {
            return fromStats;
        }
        return task.result() == null ? null : asLong(task.result().get("projectId"));
    }

    private Long asLong(Object value) {
        if (value instanceof Number n) {
            return n.longValue();
        }
        if (value instanceof String s && !s.isBlank()) {
            try {
                return Long.parseLong(s.trim());
            } catch (NumberFormatException ignored) {
                return null;
            }
        }
        return null;
    }

    @Override
    public Map<String, Object> listCandidates(Long projectId, String confidence,
                                              String decision, String keyword,
                                              int page, int pageSize,
                                              int evidenceLimit) {
        requireProject(projectId);
        if (page < 1) {
            throw new BusinessException(400, "page 必须从 1 开始");
        }
        if (pageSize < 1 || pageSize > 200) {
            throw new BusinessException(400, "pageSize 取值范围为 1..200");
        }
        if (evidenceLimit < 1 || evidenceLimit > 200) {
            throw new BusinessException(400, "evidenceLimit 取值范围为 1..200");
        }
        try {
            return engineSzzClient.getCandidates(projectId, confidence, decision,
                    keyword, page, pageSize, evidenceLimit);
        } catch (EngineSzzClient.EngineSzzException e) {
            log.warn("SZZ 候选查询失败 projectId={} reason={}", projectId, e.getMessage());
            throw toBusiness(e);
        }
    }

    @Override
    public SzzApplyResultVO apply(SzzApplyRequestDTO request) {
        if (request == null || request.projectId() == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        requireProject(request.projectId());
        String mode = request.mode() == null || request.mode().isBlank() ? "apply" : request.mode();
        if (!"review".equals(mode) && !"apply".equals(mode)) {
            throw new BusinessException(400, "mode 必须为 review 或 apply");
        }
        if (request.decisions() == null || request.decisions().isEmpty()) {
            throw new BusinessException(400, "审核决策不能为空");
        }
        for (SzzApplyRequestDTO.SzzDecisionDTO d : request.decisions()) {
            if (d.commitId() == null
                    || (!"ACCEPT".equals(d.decision()) && !"REJECT".equals(d.decision()))) {
                throw new BusinessException(400, "审核决策非法：commitId 不能为空且 decision 仅允许 ACCEPT/REJECT");
            }
        }
        try {
            Map<String, Object> result = engineSzzClient.apply(request);
            log.info("SZZ 审核{}完成 projectId={}",
                    "review".equals(mode) ? "试算" : "写回", request.projectId());
            return toApplyResult(request.projectId(), result);
        } catch (EngineSzzClient.EngineSzzException e) {
            log.warn("SZZ 审核写回失败 projectId={} reason={}", request.projectId(), e.getMessage());
            throw toBusiness(e);
        }
    }

    @Override
    public Map<String, Object> labelStats(Long projectId) {
        if (projectId != null) {
            requireProject(projectId);
        } else if (dataScopeService.visibleProjectIds() != null) {
            // 全局统计跨项目聚合，仅 ADMIN（visibleProjectIds()==null）可访问
            throw new BusinessException(403, "无权限查看全局标签统计");
        }
        try {
            return engineSzzClient.getLabelStats(projectId);
        } catch (EngineSzzClient.EngineSzzException e) {
            log.warn("SZZ 标签统计失败 projectId={} reason={}", projectId, e.getMessage());
            throw toBusiness(e);
        }
    }

    private void requireProject(Long projectId) {
        dataScopeService.requireProjectAccess(projectId);
    }

    /**
     * 引擎异常 → 业务异常：
     * 引擎业务码 400/404/409 原样透传；传输层异常（引擎不可用）按 500。
     */
    private BusinessException toBusiness(EngineSzzClient.EngineSzzException e) {
        int code = e.getEngineCode() == null ? 500 : e.getEngineCode();
        // 409 时把进行中任务 id 透传给前端，用于直接接续轮询
        if (code == 409 && e.getConflictTaskId() != null) {
            return new BusinessException(code, e.getMessage(),
                    Map.of("taskId", e.getConflictTaskId()));
        }
        return new BusinessException(code, e.getMessage());
    }

    /** 引擎 apply 响应（Map）→ 强类型结果 VO（供前端与审计切面使用）。 */
    @SuppressWarnings("unchecked")
    private SzzApplyResultVO toApplyResult(Long projectId, Map<String, Object> m) {
        return new SzzApplyResultVO(
                projectId,
                (String) m.get("mode"),
                toInt(m.get("accepted")),
                toInt(m.get("rejected")),
                toInt(m.get("wouldWrite")),
                toInt(m.get("applied")),
                (List<Map<String, Object>>) m.get("skipped"),
                (List<Map<String, Object>>) m.get("errors"),
                (Map<String, Object>) m.get("labelStats"));
    }

    private Integer toInt(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof Number n) {
            return n.intValue();
        }
        try {
            return Integer.parseInt(value.toString());
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private SzzTaskVO toTaskVO(EngineSzzClient.EngineSzzTask t) {
        List<SzzTaskVO.Step> steps = t.steps() == null ? List.of()
                : t.steps().stream()
                        .map(s -> new SzzTaskVO.Step(s.key(), s.label(), s.status()))
                        .toList();
        return new SzzTaskVO(
                t.taskId(), t.status(), t.stage(), t.percent(), t.message(),
                steps, t.stats(), t.result(), t.error(),
                t.startedAt(), t.updatedAt(), t.finishedAt());
    }
}
