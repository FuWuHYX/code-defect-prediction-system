package com.codedefect.server.service.impl;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.entity.Project;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.DashboardMapper;
import com.codedefect.server.mapper.ModelInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.DashboardService;
import com.codedefect.server.service.FusionModelResolver;
import com.codedefect.server.vo.DashboardOverviewVO;
import com.codedefect.server.vo.DashboardOverviewVO.DashboardModelVO;
import com.codedefect.server.vo.HighRiskCommitVO;
import com.codedefect.server.vo.PredictionTrendItemVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Dashboard 统计服务实现。
 *
 * 口径约定（与产品要求一致）：
 * - 已分析 / 风险分布 / 平均缺陷概率 / 趋势 / 高风险列表：
 * 仅统计「当前默认 Final Fusion 模型 + prediction_status=SUCCESS」，
 * 同一 Commit 多模型结果不重复计数；
 * - 默认模型选择规则与 PredictionServiceImpl.findFallbackFusionModel 保持一致：
 * FINAL_FUSION_LR / FINAL_FUSION_XGBOOST 中 is_default 优先、否则最新；
 * 若无，再放宽到任意启用中的 FUSION 模型；
 * - project / commit_info 计数走 MyBatis-Plus 逻辑删除自动过滤；
 * - 平均缺陷概率无数据返回 0，不返回 null。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class DashboardServiceImpl implements DashboardService {

    public static final String STATUS_SUCCESS = "SUCCESS";
    public static final int DEFAULT_DAYS = 30;
    public static final int MAX_DAYS = 90;
    public static final int DEFAULT_LIMIT = 5;
    public static final int MAX_LIMIT = 50;

    private final ProjectMapper projectMapper;
    private final CommitInfoMapper commitInfoMapper;
    private final ModelInfoMapper modelInfoMapper;
    private final DashboardMapper dashboardMapper;
    private final FusionModelResolver fusionModelResolver;
    private final DataScopeService dataScopeService;

    @Override
    @Transactional(readOnly = true)
    public DashboardOverviewVO getOverview() {
        DashboardOverviewVO vo = new DashboardOverviewVO();

        // 数据权限：ADMIN 全量（ids=null 不加过滤）；USER 仅自己项目（ids=空列表则所有指标归零）
        List<Long> visibleProjectIds = dataScopeService.visibleProjectIds();
        if (visibleProjectIds != null && visibleProjectIds.isEmpty()) {
            vo.setProjectCount(0L);
            vo.setCommitCount(0L);
            vo.setAnalyzedCommitCount(0L);
            vo.setUnanalyzedCommitCount(0L);
            vo.setLowRiskCount(0L);
            vo.setMediumRiskCount(0L);
            vo.setHighRiskCount(0L);
            vo.setAverageDefectProbability(0.0);
            ModelInfo model = resolveDefaultFusionModel();
            vo.setDefaultModel(model == null ? null : toModelVO(model));
            return vo;
        }

        vo.setProjectCount(countProjects(visibleProjectIds));
        vo.setCommitCount(countCommits(visibleProjectIds));

        ModelInfo model = resolveDefaultFusionModel();
        DashboardModelVO modelVO = null;
        long analyzed = 0;
        long low = 0;
        long medium = 0;
        long high = 0;
        double avgProbability = 0.0;

        if (model != null) {
            modelVO = toModelVO(model);
            analyzed = orZero(dashboardMapper.countAnalyzedCommits(model.getId(), visibleProjectIds));

            Map<String, Long> riskMap = new HashMap<>();
            for (Map<String, Object> row : dashboardMapper.selectRiskDistribution(model.getId(), visibleProjectIds)) {
                Object level = row.get("risk_level");
                Object cnt = row.get("cnt");
                if (level != null && cnt != null) {
                    riskMap.put(level.toString(), ((Number) cnt).longValue());
                }
            }
            low = riskMap.getOrDefault("LOW", 0L);
            medium = riskMap.getOrDefault("MEDIUM", 0L);
            high = riskMap.getOrDefault("HIGH", 0L);

            Double avg = dashboardMapper.selectAvgDefectProbability(model.getId(), visibleProjectIds);
            if (avg != null) {
                avgProbability = avg;
            }
        } else {
            log.warn("Dashboard 统计：model_info 中无可用 Final Fusion 模型，模型相关指标按 0 处理");
        }

        vo.setAnalyzedCommitCount(analyzed);
        vo.setUnanalyzedCommitCount(Math.max(0, orZero(vo.getCommitCount()) - analyzed));
        vo.setLowRiskCount(low);
        vo.setMediumRiskCount(medium);
        vo.setHighRiskCount(high);
        vo.setAverageDefectProbability(avgProbability);
        vo.setDefaultModel(modelVO);
        return vo;
    }

    @Override
    @Transactional(readOnly = true)
    public List<PredictionTrendItemVO> getPredictionTrend(Integer days) {
        int safeDays = days == null ? DEFAULT_DAYS : days;
        if (safeDays < 1 || safeDays > MAX_DAYS) {
            safeDays = DEFAULT_DAYS;
        }
        LocalDate today = LocalDate.now();
        LocalDate startDate = today.minusDays(safeDays - 1L);

        // USER 无可见项目：直接返回全 0 时间序列，避免空 IN 查询
        List<Long> visibleProjectIds = dataScopeService.visibleProjectIds();
        ModelInfo model = visibleProjectIds == null || !visibleProjectIds.isEmpty()
                ? resolveDefaultFusionModel()
                : null;
        Map<String, Map<String, Object>> rowsByDate = new HashMap<>();
        if (model != null) {
            for (Map<String, Object> row : dashboardMapper.selectPredictionTrend(model.getId(), startDate,
                    visibleProjectIds)) {
                Object statDate = row.get("stat_date");
                if (statDate != null) {
                    rowsByDate.put(statDate.toString(), row);
                }
            }
        }

        List<PredictionTrendItemVO> result = new ArrayList<>();
        DateTimeFormatter fmt = DateTimeFormatter.ISO_LOCAL_DATE;
        for (LocalDate d = startDate; !d.isAfter(today); d = d.plusDays(1)) {
            PredictionTrendItemVO item = new PredictionTrendItemVO();
            item.setDate(d.format(fmt));
            Map<String, Object> row = rowsByDate.get(d.format(fmt));
            item.setTotal(row == null ? 0L : numberValue(row.get("total")));
            item.setHighRisk(row == null ? 0L : numberValue(row.get("high_risk")));
            result.add(item);
        }
        return result;
    }

    @Override
    @Transactional(readOnly = true)
    public List<HighRiskCommitVO> getHighRiskCommits(Integer limit) {
        int safeLimit = limit == null ? DEFAULT_LIMIT : limit;
        if (safeLimit < 1 || safeLimit > MAX_LIMIT) {
            safeLimit = DEFAULT_LIMIT;
        }
        List<Long> visibleProjectIds = dataScopeService.visibleProjectIds();
        if (visibleProjectIds != null && visibleProjectIds.isEmpty()) {
            return List.of();
        }
        ModelInfo model = resolveDefaultFusionModel();
        if (model == null) {
            return List.of();
        }
        return dashboardMapper.selectHighRiskCommits(model.getId(), safeLimit, visibleProjectIds);
    }

    private long countProjects(List<Long> visibleProjectIds) {
        if (visibleProjectIds == null) {
            // ADMIN：全量（逻辑删除由 MyBatis-Plus 自动过滤）
            return projectMapper.selectCount(null);
        }
        return projectMapper.selectCount(new LambdaQueryWrapper<Project>()
                .in(Project::getId, visibleProjectIds));
    }

    private long countCommits(List<Long> visibleProjectIds) {
        if (visibleProjectIds == null) {
            return commitInfoMapper.selectCount(null);
        }
        return commitInfoMapper.selectCount(new LambdaQueryWrapper<CommitInfo>()
                .in(CommitInfo::getProjectId, visibleProjectIds));
    }

    /**
     * 当前有效 Final Fusion 模型：统一委托 {@link FusionModelResolver}，
     * 与 PredictionServiceImpl 使用同一套选择规则，避免口径漂移。
     */
    private ModelInfo resolveDefaultFusionModel() {
        return fusionModelResolver.resolveDefault();
    }

    private DashboardModelVO toModelVO(ModelInfo model) {
        DashboardModelVO vo = new DashboardModelVO();
        vo.setModelId(model.getId());
        vo.setModelName(model.getModelName());
        vo.setModelCode(model.getModelCode());
        vo.setModelVersion(model.getModelVersion());
        vo.setF1(toDouble(model.getF1Score()));
        vo.setRocAuc(toDouble(model.getRocAuc()));
        return vo;
    }

    private Long numberValue(Object v) {
        return v == null ? 0L : ((Number) v).longValue();
    }

    private long orZero(Long v) {
        return v == null ? 0L : v;
    }

    private Double toDouble(BigDecimal v) {
        return v == null ? null : v.doubleValue();
    }
}
