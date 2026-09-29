package com.codedefect.server.service.impl;

import java.util.Map;

import org.springframework.stereotype.Service;

import com.codedefect.server.client.EngineAnalysisClient;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.AnalysisService;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 模型分析服务实现：项目归属过 {@link DataScopeService} 校验，
 * 计算全部下沉到 Engine 只读内部接口，本服务只做参数校验与异常转译。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class AnalysisServiceImpl implements AnalysisService {

    private static final double DEFAULT_THRESHOLD = 0.5;

    private final DataScopeService dataScopeService;
    private final EngineAnalysisClient engineAnalysisClient;

    @Override
    public Map<String, Object> confusion(Long projectId, Long modelId, Double threshold) {
        if (projectId == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        double t = threshold == null ? DEFAULT_THRESHOLD : threshold;
        if (t < 0.01 || t > 0.99) {
            throw new BusinessException(400, "阈值取值范围为 0.01..0.99");
        }
        dataScopeService.requireProjectAccess(projectId);
        try {
            return engineAnalysisClient.confusion(projectId, modelId, t);
        } catch (EngineAnalysisClient.EngineAnalysisException e) {
            log.warn("混淆指标查询失败 projectId={} reason={}", projectId, e.getMessage());
            throw new BusinessException(
                    e.getEngineCode() == null ? 500 : e.getEngineCode(), e.getMessage());
        }
    }

    @Override
    public Map<String, Object> globalShap(Long projectId, Long modelId, Integer topN,
                                          Boolean onlyLabeled) {
        if (projectId == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        int n = topN == null ? 16 : topN;
        if (n < 1 || n > 64) {
            throw new BusinessException(400, "topN 取值范围为 1..64");
        }
        boolean labeled = onlyLabeled == null || onlyLabeled;
        dataScopeService.requireProjectAccess(projectId);
        try {
            return engineAnalysisClient.globalShap(projectId, modelId, n, labeled);
        } catch (EngineAnalysisClient.EngineAnalysisException e) {
            log.warn("全局 SHAP 查询失败 projectId={} reason={}", projectId, e.getMessage());
            throw new BusinessException(
                    e.getEngineCode() == null ? 500 : e.getEngineCode(), e.getMessage());
        }
    }
}
