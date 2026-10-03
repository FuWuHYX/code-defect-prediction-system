package com.codedefect.server.service.impl;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.codedefect.server.client.EngineExplanationClient;
import com.codedefect.server.client.EngineExplanationClient.EngineExplanationException;
import com.codedefect.server.client.EngineExplanationClient.EngineExplanationResult;
import com.codedefect.server.client.EnginePredictionClient;
import com.codedefect.server.client.EnginePredictionClient.EngineContribution;
import com.codedefect.server.client.EnginePredictionClient.EnginePredictionException;
import com.codedefect.server.client.EnginePredictionClient.EnginePredictionResult;
import com.codedefect.server.client.EnginePredictionClient.EngineShap;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.entity.PredictionResult;
import com.codedefect.server.entity.ShapResult;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ModelInfoMapper;
import com.codedefect.server.mapper.PredictionResultMapper;
import com.codedefect.server.mapper.ShapResultMapper;
import com.codedefect.server.service.FusionModelResolver;
import com.codedefect.server.service.PredictionService;
import com.codedefect.server.vo.PredictionShapVO;
import com.codedefect.server.vo.PredictionVO;
import com.codedefect.server.vo.ShapContributionVO;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * 缺陷预测服务实现。
 *
 * 职责边界：
 * - FastAPI Engine 负责特征装配 / 模型推理 / SHAP 计算，不直接写业务库；
 * - 本服务负责协议校验与 prediction_result / shap_result 落库；
 * - 同一 commit_id + model_id 唯一（uk_commit_model），重复预测只更新；
 * - 任何预测失败都落一条 prediction_status=FAILED 的记录（携带实际错误），
 * 不伪装成功；Commit 本身不存在时受外键约束无法落库，直接返回业务错误。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class PredictionServiceImpl implements PredictionService {

    public static final String STATUS_SUCCESS = "SUCCESS";
    public static final String STATUS_FAILED = "FAILED";
    public static final String EXPL_NOT_GENERATED = "NOT_GENERATED";
    public static final String EXPL_SUCCESS = "SUCCESS";
    public static final String EXPL_FAILED = "FAILED";
    public static final int DEFAULT_TOP_N = 10;
    public static final int MAX_TOP_N = 15;
    public static final int MAX_ERROR_MESSAGE_LEN = 2000;
    /** defect_type 列为 VARCHAR(500)，序列化后超出需收缩，避免严格模式写入失败 */
    public static final int MAX_DEFECT_TYPE_LEN = 500;
    /** llm_raw_response 防御性长度上限（LONGTEXT 本身足够大） */
    public static final int MAX_RAW_RESPONSE_LEN = 20000;
    public static final String SEMANTIC_FEATURE_NAME = "CODEBERT_SEMANTIC_TOTAL";

    private final EnginePredictionClient enginePredictionClient;
    private final EngineExplanationClient engineExplanationClient;
    private final CommitInfoMapper commitInfoMapper;
    private final PredictionResultMapper predictionResultMapper;
    private final ShapResultMapper shapResultMapper;
    private final ModelInfoMapper modelInfoMapper;
    private final FusionModelResolver fusionModelResolver;
    private final PlatformTransactionManager transactionManager;
    private final ObjectMapper objectMapper;

    @Override
    public PredictionVO predict(Long commitId, Integer topN) {
        if (commitId == null) {
            throw new BusinessException(400, "commitId 不能为空");
        }
        int safeTopN = normalizeTopN(topN);

        Long commitCount = commitInfoMapper.selectCount(
                new LambdaQueryWrapper<CommitInfo>().eq(CommitInfo::getId, commitId));
        if (commitCount == null || commitCount == 0) {
            // commit_id 外键约束存在，Commit 不存在时不落 FAILED 记录
            throw new BusinessException(404, "Commit 不存在：" + commitId);
        }

        // Engine 推理可能耗时较长，保持在事务外执行，避免长时间占用数据库连接；
        // 仅落库阶段使用短事务保证 prediction_result + shap_result 的原子性
        EnginePredictionResult result;
        try {
            result = enginePredictionClient.predict(commitId, safeTopN);
        } catch (EnginePredictionException e) {
            log.warn("Engine 预测失败 commitId={} code={} msg={}",
                    commitId, e.getErrorCode(), e.getMessage());
            // 引擎 4xx（参数非法）直接返回 400，不落 FAILED 记录污染预测历史
            if ("ENGINE_BAD_REQUEST".equals(e.getErrorCode())) {
                throw new BusinessException(400, "预测请求参数错误：" + e.getMessage());
            }
            recordFailedPrediction(commitId, e.getErrorCode(), e.getMessage());
            throw new BusinessException(500, "AI 引擎预测失败：" + e.getMessage());
        }

        if (result.modelId() == null
                || modelInfoMapper.selectById(result.modelId()) == null) {
            // 引擎返回的模型在业务库不存在，无法以该 model_id 落库；
            // 仍需落一条 FAILED 记录，避免前端重新加载时展示上一条 SUCCESS 的过期结论
            recordFailedPrediction(commitId, "MODEL_NOT_REGISTERED",
                    "引擎返回的模型不存在或未注册：modelId=" + result.modelId());
            throw new BusinessException(500,
                    "引擎返回的模型不存在或未注册：modelId=" + result.modelId());
        }
        validateProbabilityRange(commitId, result);

        TransactionTemplate tx = new TransactionTemplate(transactionManager);
        Long predictionId = tx.execute(status -> {
            Long id = upsertSuccess(result);
            replaceShapRows(id, result.shap());
            return id;
        });

        log.info("预测落库完成 commitId={} modelId={} predictionId={} label={} p={} risk={} shap={}",
                commitId, result.modelId(), predictionId, result.predictionLabel(),
                result.defectProbability(), result.riskLevel(),
                result.shap() == null ? "NONE" : result.shap().status());
        return getLatest(commitId);
    }

    @Override
    public PredictionVO getLatest(Long commitId) {
        if (commitId == null) {
            throw new BusinessException(400, "commitId 不能为空");
        }
        PredictionResult row = predictionResultMapper.selectOne(
                new LambdaQueryWrapper<PredictionResult>()
                        .eq(PredictionResult::getCommitId, commitId)
                        // id desc 兜底：同秒内多次预测（updateTime 相同）时仍取最新一条
                        .orderByDesc(PredictionResult::getUpdateTime)
                        .orderByDesc(PredictionResult::getId)
                        .last("LIMIT 1"));
        if (row == null) {
            throw new BusinessException(404, "该 Commit 暂无预测结果：" + commitId);
        }
        return toPredictionVO(row);
    }

    @Override
    public PredictionShapVO getShap(Long commitId, Integer topN) {
        if (commitId == null) {
            throw new BusinessException(400, "commitId 不能为空");
        }
        int safeTopN = normalizeTopN(topN);

        PredictionResult row = predictionResultMapper.selectOne(
                new LambdaQueryWrapper<PredictionResult>()
                        .eq(PredictionResult::getCommitId, commitId)
                        // id desc 兜底：同秒内多次预测（updateTime 相同）时仍取最新一条
                        .orderByDesc(PredictionResult::getUpdateTime)
                        .orderByDesc(PredictionResult::getId)
                        .last("LIMIT 1"));
        if (row == null) {
            throw new BusinessException(404, "该 Commit 暂无预测结果：" + commitId);
        }
        if (STATUS_FAILED.equals(row.getPredictionStatus())) {
            throw new BusinessException(404,
                    "该 Commit 最近一次预测失败（" + row.getErrorMessage() + "），无 SHAP 结果");
        }

        List<ShapResult> all = shapResultMapper.selectList(
                new LambdaQueryWrapper<ShapResult>()
                        .eq(ShapResult::getPredictionId, row.getId()));
        ShapResult semanticRow = all.stream()
                .filter(s -> SEMANTIC_FEATURE_NAME.equals(s.getFeatureName()))
                .findFirst().orElse(null);
        List<ShapContributionVO> top = all.stream()
                .filter(s -> !SEMANTIC_FEATURE_NAME.equals(s.getFeatureName()))
                .sorted(Comparator.comparing(ShapResult::getRankNo,
                        Comparator.nullsLast(Integer::compareTo)))
                .limit(safeTopN)
                .map(this::toContributionVO)
                .toList();

        ModelInfo model = modelInfoMapper.selectById(row.getModelId());
        PredictionShapVO vo = new PredictionShapVO();
        vo.setCommitId(commitId);
        vo.setPredictionId(row.getId());
        vo.setModelCode(model == null ? null : model.getModelCode());
        vo.setModelVersion(model == null ? null : model.getModelVersion());
        vo.setModelName(model == null ? null : model.getModelName());
        vo.setTopN(top.size());
        vo.setContributions(top);
        double defectProbability = row.getDefectProbability() == null
                ? Double.NaN
                : row.getDefectProbability().doubleValue();
        if (!Double.isNaN(defectProbability)) {
            vo.setDefectProbability(defectProbability);
        }
        if (semanticRow != null && semanticRow.getShapValue() != null) {
            vo.setSemanticTotalContribution(semanticRow.getShapValue());
            vo.setSemanticAbsContribution(Math.abs(semanticRow.getShapValue()));
            vo.setSemanticFeature(toContributionVO(semanticRow));
        }
        fillShapMetadata(vo, model, defectProbability, all);
        return vo;
    }

    /**
     * 填充解释器元数据（shap_result 无对应列且不改表结构）：
     * explainerType/valueUnit 由模型 code 确定性映射；
     * predictionValue 由缺陷概率反算 logit（Engine 推理 p=sigmoid(logit) 的逆运算）；
     * baseValue 由 SHAP 可加性恢复：base = logit(p) - Σ全部783维贡献，
     * 其中 768 维语义贡献已聚合为 semantic 行，即对库内全部行求和。
     */
    private void fillShapMetadata(PredictionShapVO vo, ModelInfo model,
            double defectProbability, List<ShapResult> allRows) {
        if (model != null) {
            vo.setExplainerType(switch (model.getModelCode()) {
                case "FINAL_FUSION_XGBOOST" -> "TreeExplainer";
                case "FINAL_FUSION_LR" -> "LinearExplainer";
                default -> null;
            });
        }
        vo.setValueUnit("LOG_ODDS");
        // p 恰为 0/1 时 logit 无界，置空而非伪造无穷大
        if (Double.isNaN(defectProbability)
                || defectProbability <= 0.0 || defectProbability >= 1.0
                || allRows.isEmpty()) {
            return;
        }
        double logit = Math.log(defectProbability / (1.0 - defectProbability));
        double totalShap = allRows.stream()
                .filter(s -> s.getShapValue() != null)
                .mapToDouble(ShapResult::getShapValue)
                .sum();
        vo.setPredictionValue(logit);
        vo.setBaseValue(logit - totalShap);
    }

    // ---------------------------------------------------------------
    // LLM 风险解释
    // ---------------------------------------------------------------

    @Override
    public PredictionVO generateExplanation(Long commitId, Integer topN, boolean refresh) {
        if (commitId == null) {
            throw new BusinessException(400, "commitId 不能为空");
        }
        int safeTopN = normalizeTopN(topN);

        PredictionResult latest = findLatestPrediction(commitId);
        if (latest == null) {
            throw new BusinessException(404, "该 Commit 暂无预测结果，请先完成预测：" + commitId);
        }
        if (STATUS_FAILED.equals(latest.getPredictionStatus())) {
            // 预测本身失败时没有可解释的结论，禁止调用 LLM
            throw new BusinessException(409,
                    "最近一次预测失败，无法生成 AI 解释，请先重新预测成功");
        }

        EngineExplanationResult r;
        try {
            r = engineExplanationClient.explain(commitId, safeTopN, refresh);
            validateExplanationResult(r);
        } catch (EngineExplanationException e) {
            log.warn("LLM 解释失败 commitId={} code={} msg={}",
                    commitId, e.getErrorCode(), e.getMessage());
            // 引擎 4xx（参数非法）直接返回 400，不把解释状态置为 FAILED
            if ("ENGINE_BAD_REQUEST".equals(e.getErrorCode())) {
                throw new BusinessException(400, "解释请求参数错误：" + e.getMessage());
            }
            recordFailedExplanation(latest, e.getMessage());
            throw new BusinessException(500, "AI 解释生成失败：" + e.getMessage());
        } catch (BusinessException e) {
            // 引擎返回结构不合法：与调用失败同等处理，必须落 FAILED 并清空旧解释，
            // 否则前端会在旧 SUCCESS 状态下继续展示过期结论（严重误导）
            log.warn("LLM 解释校验失败 commitId={} reason={}", commitId, e.getMessage());
            recordFailedExplanation(latest, e.getMessage());
            throw e;
        }

        // 优先更新引擎返回模型对应的行（正常与 latest 相同）；找不到则更新最新行
        PredictionResult target = latest;
        if (r.modelId() != null && !r.modelId().equals(latest.getModelId())) {
            PredictionResult matched = findExisting(commitId, r.modelId());
            if (matched != null) {
                target = matched;
            }
        }
        updateExplanationColumns(target.getId(), r);
        log.info("LLM 解释落库成功 predictionId={} provider={} model={} defectTypes={}",
                target.getId(), r.llmProvider(), r.llmModel(),
                r.defectType() == null ? 0 : r.defectType().size());
        return getLatest(commitId);
    }

    private void validateExplanationResult(EngineExplanationResult r) {
        if (r.changeSummary() == null || r.changeSummary().isBlank()) {
            throw new BusinessException(500, "Engine 返回的解释缺少 changeSummary");
        }
        if (r.riskReason() == null || r.riskReason().isBlank()) {
            throw new BusinessException(500, "Engine 返回的解释缺少 riskReason");
        }
        if (r.llmProvider() == null || r.llmModel() == null) {
            throw new BusinessException(500, "Engine 返回缺少 LLM 提供商标识");
        }
    }

    /**
     * 成功：只更新 LLM 相关列（显式 set，绝不触碰预测标签/概率/风险等列），
     * 同时清空历史失败错误。同一行重复生成即覆盖，不新增记录。
     */
    private void updateExplanationColumns(Long predictionId, EngineExplanationResult r) {
        String raw = r.rawResponse();
        if (raw != null && raw.length() > MAX_RAW_RESPONSE_LEN) {
            raw = raw.substring(0, MAX_RAW_RESPONSE_LEN);
        }
        int affected = predictionResultMapper.update(null,
                new LambdaUpdateWrapper<PredictionResult>()
                        .eq(PredictionResult::getId, predictionId)
                        .set(PredictionResult::getLlmProvider, r.llmProvider())
                        .set(PredictionResult::getLlmModel, r.llmModel())
                        .set(PredictionResult::getChangeSummary, r.changeSummary())
                        .set(PredictionResult::getRiskReason, r.riskReason())
                        .set(PredictionResult::getDefectType,
                                fitVarchar(toJsonArray(r.defectType()), MAX_DEFECT_TYPE_LEN))
                        .set(PredictionResult::getRiskCode, toJsonArray(r.riskCode()))
                        .set(PredictionResult::getModifySuggestion,
                                toJsonArray(r.modifySuggestion()))
                        .set(PredictionResult::getTestSuggestion,
                                toJsonArray(r.testSuggestion()))
                        .set(PredictionResult::getLlmRawResponse, raw)
                        .set(PredictionResult::getExplanationStatus, EXPL_SUCCESS)
                        .set(PredictionResult::getExplanationError, null));
        if (affected == 0) {
            throw new BusinessException(500,
                    "解释结果落库失败：prediction_result 行不存在 id=" + predictionId);
        }
    }

    /**
     * 失败：独立短事务写 explanation_status=FAILED + 实际错误。
     * generateExplanation() 本身无外层事务，这里用 TransactionTemplate
     * 将"失败标记 + 旧解释清空"作为一个原子单元提交，只改解释状态与本预测结果，
     * 不清空已有预测结果。
     *
     * 关键：旧解释（上一次 SUCCESS）的全部内容必须显式清空，
     * 否则前端会在“解释失败”状态下继续展示过期结论，属于严重误导。
     */
    private void recordFailedExplanation(PredictionResult row, String errorMessage) {
        TransactionTemplate tx = new TransactionTemplate(transactionManager);
        try {
            tx.executeWithoutResult(status -> predictionResultMapper.update(null,
                    new LambdaUpdateWrapper<PredictionResult>()
                            .eq(PredictionResult::getId, row.getId())
                            .set(PredictionResult::getExplanationStatus, EXPL_FAILED)
                            .set(PredictionResult::getExplanationError, truncate(errorMessage))
                            // 清空旧的成功解释内容（含数组 JSON 列与 LLM 原始返回）
                            .set(PredictionResult::getLlmProvider, null)
                            .set(PredictionResult::getLlmModel, null)
                            .set(PredictionResult::getChangeSummary, null)
                            .set(PredictionResult::getRiskReason, null)
                            .set(PredictionResult::getDefectType, null)
                            .set(PredictionResult::getRiskCode, null)
                            .set(PredictionResult::getModifySuggestion, null)
                            .set(PredictionResult::getTestSuggestion, null)
                            .set(PredictionResult::getLlmRawResponse, null)));
        } catch (Exception ex) {
            log.error("FAILED 解释状态落库异常 predictionId={}", row.getId(), ex);
        }
    }

    private String toJsonArray(List<String> items) {
        List<String> safe = items == null ? List.of()
                : items.stream()
                        .filter(s -> s != null && !s.isBlank())
                        .toList();
        try {
            return objectMapper.writeValueAsString(safe);
        } catch (JsonProcessingException e) {
            return "[]";
        }
    }

    /**
     * VARCHAR(500) 列保护：JSON 超长时逐项丢弃尾部元素；单项仍超长则硬截断。
     */
    private String fitVarchar(String jsonArray, int maxLen) {
        if (jsonArray == null || jsonArray.length() <= maxLen) {
            return jsonArray;
        }
        List<String> items;
        try {
            items = objectMapper.readValue(jsonArray, new TypeReference<List<String>>() {
            });
        } catch (JsonProcessingException e) {
            return jsonArray.substring(0, maxLen);
        }
        List<String> current = items;
        while (current.size() > 1) {
            current = current.subList(0, current.size() - 1);
            String shrunk = toJsonArray(current);
            if (shrunk.length() <= maxLen) {
                return shrunk;
            }
        }
        String single = toJsonArray(current);
        return single.length() <= maxLen ? single : single.substring(0, maxLen);
    }

    private PredictionResult findLatestPrediction(Long commitId) {
        return predictionResultMapper.selectOne(
                new LambdaQueryWrapper<PredictionResult>()
                        .eq(PredictionResult::getCommitId, commitId)
                        // id desc 兜底：同秒内多次预测（updateTime 相同）时仍取最新一条
                        .orderByDesc(PredictionResult::getUpdateTime)
                        .orderByDesc(PredictionResult::getId)
                        .last("LIMIT 1"));
    }

    // ---------------------------------------------------------------
    // 落库
    // ---------------------------------------------------------------

    private Long upsertSuccess(EnginePredictionResult r) {
        PredictionResult existing = findExisting(r.commitId(), r.modelId());
        PredictionResult entity = new PredictionResult();
        entity.setCommitId(r.commitId());
        entity.setModelId(r.modelId());
        entity.setPredictionLabel(r.predictionLabel());
        entity.setDefectProbability(BigDecimal.valueOf(r.defectProbability()));
        entity.setNormalProbability(r.normalProbability() == null
                ? BigDecimal.valueOf(1.0 - r.defectProbability())
                : BigDecimal.valueOf(r.normalProbability()));
        entity.setRiskLevel(r.riskLevel());
        entity.setThresholdValue(r.thresholdValue() == null
                ? BigDecimal.valueOf(0.5)
                : BigDecimal.valueOf(r.thresholdValue()));
        entity.setInferenceTimeMs(r.inferenceTimeMs());
        entity.setPredictionStatus(STATUS_SUCCESS);
        entity.setErrorMessage(null);

        if (existing != null) {
            entity.setId(existing.getId());
            predictionResultMapper.updateById(entity);
            // MyBatis-Plus 默认 NOT_NULL 策略不会把 error_message 更新为 null，显式清空
            if (existing.getErrorMessage() != null) {
                predictionResultMapper.update(null,
                        new LambdaUpdateWrapper<PredictionResult>()
                                .eq(PredictionResult::getId, existing.getId())
                                .set(PredictionResult::getErrorMessage, null));
            }
            return existing.getId();
        }
        try {
            predictionResultMapper.insert(entity);
        } catch (DuplicateKeyException e) {
            // 并发重复预测：回查后更新，不产生重复记录
            PredictionResult again = findExisting(r.commitId(), r.modelId());
            if (again == null) {
                throw e;
            }
            entity.setId(again.getId());
            predictionResultMapper.updateById(entity);
            predictionResultMapper.update(null,
                    new LambdaUpdateWrapper<PredictionResult>()
                            .eq(PredictionResult::getId, again.getId())
                            .set(PredictionResult::getErrorMessage, null));
            return again.getId();
        }
        return entity.getId();
    }

    private void recordFailedPrediction(Long commitId, EnginePredictionException e) {
        recordFailedPrediction(commitId, e.getErrorCode(), e.getMessage());
    }

    /**
     * 预测失败（Engine 异常或返回数据非法）统一落 FAILED 记录。
     * predict() 已把 Engine 调用移出事务（无外层事务），
     * 这里用独立短事务提交 FAILED 记录，
     * 保证“失败也落库、且不伪装成功”的协议不被回滚掉。
     */
    private void recordFailedPrediction(Long commitId, String errorCode, String message) {
        TransactionTemplate tx = new TransactionTemplate(transactionManager);
        try {
            tx.executeWithoutResult(status -> doRecordFailed(commitId, errorCode, message));
        } catch (Exception ex) {
            // 失败落库本身不能影响主流程的错误返回
            log.error("FAILED 预测落库异常 commitId={}", commitId, ex);
        }
    }

    private void doRecordFailed(Long commitId, String errorCode, String message) {
        ModelInfo fallback = findFallbackFusionModel();
        if (fallback == null) {
            // 无可用 Final Fusion 模型时放宽到任意启用中的模型：
            // FAILED 记录的 model_id 仅为满足外键约束，不参与任何推理或默认模型选择
            fallback = modelInfoMapper.selectOne(new LambdaQueryWrapper<ModelInfo>()
                    .eq(ModelInfo::getStatus, 1)
                    .orderByDesc(ModelInfo::getIsDefault)
                    .orderByDesc(ModelInfo::getId)
                    .last("LIMIT 1"));
        }
        if (fallback == null) {
            log.error("无法记录 FAILED 预测：model_info 中无任何启用中的模型 commitId={}",
                    commitId);
            return;
        }
        String errorMessage = truncate(message);
        PredictionResult existing = findExisting(commitId, fallback.getId());
        PredictionResult entity = new PredictionResult();
        entity.setCommitId(commitId);
        entity.setModelId(fallback.getId());
        // 失败结果没有有效预测：标签/概率/风险等级一律清空（不保留上一次 SUCCESS 的值）
        entity.setPredictionLabel(null);
        entity.setDefectProbability(null);
        entity.setNormalProbability(null);
        entity.setRiskLevel(null);
        entity.setThresholdValue(BigDecimal.valueOf(0.5));
        entity.setInferenceTimeMs(null);
        entity.setPredictionStatus(STATUS_FAILED);
        entity.setErrorMessage(errorMessage);

        Long predictionId;
        if (existing != null) {
            entity.setId(existing.getId());
            predictionResultMapper.updateById(entity);
            predictionId = existing.getId();
        } else {
            try {
                predictionResultMapper.insert(entity);
                predictionId = entity.getId();
            } catch (DuplicateKeyException dup) {
                PredictionResult again = findExisting(commitId, fallback.getId());
                if (again == null) {
                    throw dup;
                }
                entity.setId(again.getId());
                predictionResultMapper.updateById(entity);
                predictionId = again.getId();
            }
        }
        // MyBatis-Plus NOT_NULL 更新策略会跳过 null 字段，必须显式清空，
        // 否则上一次 SUCCESS 的标签/概率/风险等级/推理耗时会残留在 FAILED 行上。
        predictionResultMapper.update(null,
                new LambdaUpdateWrapper<PredictionResult>()
                        .eq(PredictionResult::getId, predictionId)
                        .set(PredictionResult::getPredictionLabel, null)
                        .set(PredictionResult::getDefectProbability, null)
                        .set(PredictionResult::getNormalProbability, null)
                        .set(PredictionResult::getRiskLevel, null)
                        .set(PredictionResult::getInferenceTimeMs, null));
        // 失败记录不应保留旧 SHAP
        shapResultMapper.delete(new LambdaQueryWrapper<ShapResult>()
                .eq(ShapResult::getPredictionId, predictionId));
        log.warn("FAILED 预测已落库 predictionId={} modelId={} errorCode={}",
                predictionId, fallback.getId(), errorCode);
    }

    private void replaceShapRows(Long predictionId, EngineShap shap) {
        shapResultMapper.delete(new LambdaQueryWrapper<ShapResult>()
                .eq(ShapResult::getPredictionId, predictionId));
        if (shap == null || !STATUS_SUCCESS.equals(shap.status())
                || shap.jitContributions() == null) {
            log.info("无有效 SHAP 结果可落库 predictionId={} status={}",
                    predictionId, shap == null ? "NONE" : shap.status());
            return;
        }
        List<ShapResult> rows = new ArrayList<>();
        for (EngineContribution c : shap.jitContributions()) {
            if (c == null || c.featureName() == null) {
                continue;
            }
            rows.add(buildShapRow(predictionId, c.featureName(),
                    c.featureDisplayName(), c.featureValue(),
                    c.shapValue(), c.rank(), c.contribution()));
        }
        if (shap.semanticFeature() != null) {
            EngineContribution s = shap.semanticFeature();
            rows.add(buildShapRow(predictionId, SEMANTIC_FEATURE_NAME,
                    s.featureDisplayName(), null, s.shapValue(), 0,
                    s.contribution()));
        }
        for (ShapResult row : rows) {
            shapResultMapper.insert(row);
        }
        log.info("SHAP 落库 predictionId={} jitRows={} semantic=1",
                predictionId, rows.size() - (shap.semanticFeature() == null ? 0 : 1));
    }

    private ShapResult buildShapRow(Long predictionId, String featureName,
            String displayName, Double featureValue,
            Double shapValue, Integer rank,
            String contribution) {
        ShapResult row = new ShapResult();
        row.setPredictionId(predictionId);
        row.setFeatureName(featureName);
        row.setFeatureDisplayName(displayName);
        row.setFeatureValue(featureValue == null ? null : String.valueOf(featureValue));
        row.setShapValue(shapValue);
        row.setContribution(contribution);
        row.setRankNo(rank);
        return row;
    }

    // ---------------------------------------------------------------
    // 查询辅助
    // ---------------------------------------------------------------

    private PredictionResult findExisting(Long commitId, Long modelId) {
        return predictionResultMapper.selectOne(
                new LambdaQueryWrapper<PredictionResult>()
                        .eq(PredictionResult::getCommitId, commitId)
                        .eq(PredictionResult::getModelId, modelId)
                        .last("LIMIT 1"));
    }

    /**
     * Spring 侧兜底模型选择（仅用于 FAILED 记录的 model_id 外键）：
     * 统一委托给 {@link FusionModelResolver}，与 Engine 解析策略保持一致
     * （FUSION + 启用 + 合法 Final Fusion code + is_default 优先 + id 最新 + 文件存在）。
     * 成功路径的模型以 Engine 返回的 modelId 为准。
     */
    private ModelInfo findFallbackFusionModel() {
        return fusionModelResolver.resolveDefault();
    }

    /**
     * 校验 Engine 返回数据的合法性。非法返回即视为本次预测失败，
     * 与 Engine 异常同样落 FAILED 记录，避免前端重新加载时
     * 展示上一条 SUCCESS 的过期结论。
     */
    private void validateProbabilityRange(Long commitId, EnginePredictionResult r) {
        try {
            doValidateProbability(r);
        } catch (BusinessException e) {
            recordFailedPrediction(commitId, "INVALID_ENGINE_RESPONSE", e.getMessage());
            throw e;
        }
    }

    private void doValidateProbability(EnginePredictionResult r) {
        double p = r.defectProbability() == null ? Double.NaN : r.defectProbability();
        if (!(p >= 0.0 && p <= 1.0)) {
            throw new BusinessException(500,
                    "Engine 返回的缺陷概率越界：" + r.defectProbability());
        }
        if (r.predictionLabel() == null
                || (r.predictionLabel() != 0 && r.predictionLabel() != 1)) {
            throw new BusinessException(500,
                    "Engine 返回的预测标签非法：" + r.predictionLabel());
        }
        if (r.riskLevel() == null || r.riskLevel().isBlank()) {
            throw new BusinessException(500, "Engine 未返回风险等级");
        }
    }

    private int normalizeTopN(Integer topN) {
        if (topN == null) {
            return DEFAULT_TOP_N;
        }
        if (topN < 1 || topN > MAX_TOP_N) {
            throw new BusinessException(400, "topN 必须在 1~15 之间");
        }
        return topN;
    }

    private String truncate(String message) {
        if (message == null) {
            return "未知错误";
        }
        return message.length() > MAX_ERROR_MESSAGE_LEN
                ? message.substring(0, MAX_ERROR_MESSAGE_LEN)
                : message;
    }

    private PredictionVO toPredictionVO(PredictionResult row) {
        PredictionVO vo = new PredictionVO();
        vo.setId(row.getId());
        vo.setCommitId(row.getCommitId());
        vo.setModelId(row.getModelId());
        vo.setPredictionLabel(row.getPredictionLabel());
        vo.setDefectProbability(row.getDefectProbability());
        vo.setNormalProbability(row.getNormalProbability());
        vo.setRiskLevel(row.getRiskLevel());
        vo.setThresholdValue(row.getThresholdValue());
        vo.setInferenceTimeMs(row.getInferenceTimeMs());
        vo.setPredictionStatus(row.getPredictionStatus());
        vo.setErrorMessage(row.getErrorMessage());
        vo.setCreateTime(row.getCreateTime());
        vo.setUpdateTime(row.getUpdateTime());
        ModelInfo model = modelInfoMapper.selectById(row.getModelId());
        if (model != null) {
            vo.setModelName(model.getModelName());
            vo.setModelCode(model.getModelCode());
            vo.setModelVersion(model.getModelVersion());
        }
        if (STATUS_FAILED.equals(row.getPredictionStatus())) {
            vo.setShapStatus("NOT_GENERATED");
        } else {
            Long shapCount = shapResultMapper.selectCount(
                    new LambdaQueryWrapper<ShapResult>()
                            .eq(ShapResult::getPredictionId, row.getId()));
            vo.setShapStatus(shapCount != null && shapCount > 0 ? "SUCCESS" : "FAILED");
        }
        fillExplanationFields(vo, row);
        return vo;
    }

    /** 回填 LLM 解释字段；数组列（JSON 字符串）仅在解释成功时解析，其余状态给空列表。 */
    private void fillExplanationFields(PredictionVO vo, PredictionResult row) {
        vo.setExplanationStatus(
                row.getExplanationStatus() == null ? EXPL_NOT_GENERATED
                        : row.getExplanationStatus());
        vo.setExplanationError(row.getExplanationError());
        vo.setLlmProvider(row.getLlmProvider());
        vo.setLlmModel(row.getLlmModel());
        vo.setChangeSummary(row.getChangeSummary());
        vo.setRiskReason(row.getRiskReason());
        vo.setDefectType(List.of());
        vo.setRiskCode(List.of());
        vo.setModifySuggestion(List.of());
        vo.setTestSuggestion(List.of());
        if (EXPL_SUCCESS.equals(row.getExplanationStatus())) {
            vo.setDefectType(parseJsonArray(row.getDefectType()));
            vo.setRiskCode(parseJsonArray(row.getRiskCode()));
            vo.setModifySuggestion(parseJsonArray(row.getModifySuggestion()));
            vo.setTestSuggestion(parseJsonArray(row.getTestSuggestion()));
        }
    }

    private List<String> parseJsonArray(String json) {
        if (json == null || json.isBlank()) {
            return List.of();
        }
        try {
            List<String> items = objectMapper.readValue(
                    json, new TypeReference<List<String>>() {
                    });
            return items == null ? List.of() : items;
        } catch (JsonProcessingException e) {
            log.warn("LLM 数组字段 JSON 解析失败，按空数组处理：{}", json, e);
            return List.of();
        }
    }

    private ShapContributionVO toContributionVO(ShapResult row) {
        ShapContributionVO vo = new ShapContributionVO();
        vo.setFeatureName(row.getFeatureName());
        vo.setFeatureDisplayName(row.getFeatureDisplayName());
        vo.setFeatureValue(row.getFeatureValue());
        vo.setShapValue(row.getShapValue());
        vo.setAbsShapValue(row.getShapValue() == null ? null : Math.abs(row.getShapValue()));
        vo.setRank(row.getRankNo());
        vo.setContribution(row.getContribution());
        return vo;
    }
}
