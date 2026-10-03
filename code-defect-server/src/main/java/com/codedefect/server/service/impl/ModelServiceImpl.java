package com.codedefect.server.service.impl;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.codedefect.server.client.EngineFusionTrainClient;
import com.codedefect.server.client.EngineFusionTrainClient.EngineFusionTask;
import com.codedefect.server.client.EngineFusionTrainClient.Step;
import com.codedefect.server.client.EngineModelClient;
import com.codedefect.server.client.EngineModelClient.EngineTrainMetrics;
import com.codedefect.server.client.EngineModelClient.EngineTrainResult;
import com.codedefect.server.dto.ModelTrainDTO;
import com.codedefect.server.dto.ModelTrainRequestDTO;
import com.codedefect.server.dto.TrainingSampleDTO;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.FeatureData;
import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.entity.PredictionResult;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.FeatureDataMapper;
import com.codedefect.server.mapper.ModelInfoMapper;
import com.codedefect.server.mapper.PredictionResultMapper;
import com.codedefect.server.mapper.SysOperationLogMapper;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.security.SecurityUtils;
import com.codedefect.server.service.FusionModelResolver;
import com.codedefect.server.service.LabelService;
import com.codedefect.server.service.ModelService;
import com.codedefect.server.service.OperationLogService;
import com.codedefect.server.vo.FusionTrainTaskVO;
import com.codedefect.server.vo.LabelStatsVO;
import com.codedefect.server.vo.ModelVO;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.util.StringUtils;

/**
 * 模型管理 Service 实现。
 *
 * 数据流：commit_info(已治理标签) × feature_data(feature_version)
 * → TrainingSampleDTO 列表 → FastAPI /models/train → model_info。
 *
 * 标签治理约定：
 *   - 仅使用 label_source IN (MANUAL / DATASET / SZZ) 的标注样本参与训练；
 *   - defect_label 非空但 label_source 为空的记录视为临时测试标签，
 *     识别、排除（本类 buildSamples）并可经 /api/labels/cleanup-temporary 清理；
 *   - NULL 标签永不参与训练。
 *
 * 注意：commitId / commitHash / author / message / projectId / commitTime 等
 * 标识信息只用于样本组装、TIME_BASED 划分排序与链路追踪，
 * 绝不作为模型输入特征（Engine 侧同样保证）。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class ModelServiceImpl implements ModelService {

    /** 默认模型（全 15 维 FUSION） */
    public static final String DEFAULT_MODEL_CODE = "xgboost-fusion";
    public static final String DEFAULT_MODEL_NAME = "XGBoost Fusion";
    public static final String DEFAULT_FEATURE_VERSION = "v1";
    public static final String DEFAULT_FEATURE_GROUP = "FUSION";
    public static final String DEFAULT_SPLIT_METHOD = "TIME_BASED";
    private static final double DEFAULT_TEST_SIZE = 0.2;
    private static final int DEFAULT_RANDOM_STATE = 42;
    private static final Pattern VERSION_PATTERN = Pattern.compile("^v(\\d+)$");

    /** 特征组 → (model_code, model_name)，三组实验各存独立模型 */
    private static final Map<String, String[]> GROUP_MODELS = Map.of(
            "CODE", new String[]{"xgboost-code", "XGBoost Code"},
            "HISTORY", new String[]{"xgboost-history", "XGBoost History"},
            "FUSION", new String[]{"xgboost-fusion", "XGBoost Fusion"});
    private static final List<String> COMPARE_GROUPS = List.of("CODE", "HISTORY", "FUSION");
    private static final String MODEL_TYPE_FUSION = "FUSION";
    private static final Integer STATUS_ENABLED = 1;

    private final CommitInfoMapper commitInfoMapper;
    private final FeatureDataMapper featureDataMapper;
    private final ModelInfoMapper modelInfoMapper;
    private final PredictionResultMapper predictionResultMapper;
    private final SysOperationLogMapper sysOperationLogMapper;
    private final EngineModelClient engineModelClient;
    private final LabelService labelService;
    private final FusionModelResolver fusionModelResolver;
    private final TransactionTemplate transactionTemplate;
    private final EngineFusionTrainClient engineFusionTrainClient;
    private final OperationLogService operationLogService;
    private final ObjectMapper objectMapper;

    /**
     * synchronized：版本号计算（nextModelVersion）与 Engine 训练、model_info
     * 插入之间存在窗口，并发训练可能取到相同 model_version 并互相覆盖模型文件；
     * 训练本身是重操作，串行化开销可接受。
     */
    @Override
    public synchronized ModelVO train(ModelTrainRequestDTO request) {
        TrainContext ctx = prepare(request);
        String[] codeName = GROUP_MODELS.get(ctx.featureGroup());
        String modelVersion = nextModelVersion(codeName[0]);

        EngineTrainResult result = callEngine(ctx, ctx.featureGroup(), codeName, modelVersion);

        Long id = transactionTemplate.execute(status -> insertModelInfo(result, ctx.featureVersion()));
        log.info("模型训练完成并入库 modelId={} modelCode={} version={} split={}",
                id, result.modelCode(), result.modelVersion(), result.splitMethod());
        return getById(id);
    }

    @Override
    public synchronized List<ModelVO> compare(ModelTrainRequestDTO request) {
        TrainContext ctx = prepare(request);
        // 三个特征组使用完全相同的样本、参数、划分方式与随机种子
        List<String> versions = new ArrayList<>();
        for (String group : COMPARE_GROUPS) {
            versions.add(nextModelVersion(GROUP_MODELS.get(group)[0]));
        }

        // 先完成全部 Engine 训练（不触库），任一组失败则整体失败，不产生半成品 model_info
        List<EngineTrainResult> results = new ArrayList<>();
        for (int i = 0; i < COMPARE_GROUPS.size(); i++) {
            String group = COMPARE_GROUPS.get(i);
            results.add(callEngine(ctx, group, GROUP_MODELS.get(group), versions.get(i)));
        }

        List<Long> ids = transactionTemplate.execute(status -> {
            List<Long> inserted = new ArrayList<>();
            for (EngineTrainResult result : results) {
                inserted.add(insertModelInfo(result, ctx.featureVersion()));
            }
            return inserted;
        });

        List<ModelVO> vos = new ArrayList<>();
        for (Long id : ids) {
            vos.add(getById(id));
        }
        log.info("三组对比实验完成 groups={} versions={}", COMPARE_GROUPS, versions);

        // best-effort 导出实验结果到 Engine results/（失败不影响训练主流程）
        exportExperimentResult(ctx, versions, results);
        return vos;
    }

    @Override
    public List<ModelVO> list() {
        Long activeId = currentActiveModelId();
        Set<Long> referencedIds = loadReferencedModelIds();
        return modelInfoMapper.selectList(new LambdaQueryWrapper<ModelInfo>()
                        .orderByDesc(ModelInfo::getId))
                .stream().map(info -> toRichVO(info, activeId, referencedIds)).toList();
    }

    /** 激活上线门禁阈值 */
    private static final java.math.BigDecimal GATE_MIN_F1 =
            new java.math.BigDecimal("0.01");
    private static final java.math.BigDecimal GATE_MIN_ROC_AUC =
            new java.math.BigDecimal("0.60");
    private static final int GATE_MIN_TRAIN_SAMPLES = 30;

    @Override
    public ModelVO activate(Long id) {
        return activate(id, false);
    }

    @Override
    public ModelVO activate(Long id, boolean force) {
        ModelInfo info = requireModel(id);
        if (!MODEL_TYPE_FUSION.equals(info.getModelType())
                || !FusionModelResolver.FINAL_FUSION_CODES.contains(info.getModelCode())) {
            throw new BusinessException(400,
                    "仅 Final Fusion 模型（FINAL_FUSION_LR / FINAL_FUSION_XGBOOST）可设为激活");
        }
        if (!STATUS_ENABLED.equals(info.getStatus())) {
            throw new BusinessException(400, "模型已停用，请先启用后再激活");
        }
        if (!fusionModelResolver.modelFileExists(info)) {
            throw new BusinessException(400, "模型文件不存在或已丢失，无法激活");
        }

        // 上线门禁：指标异常 / 样本过少时要求二次确认（force=true 可覆盖）
        List<String> gateWarnings = activateGateWarnings(info);
        if (!gateWarnings.isEmpty() && !force) {
            throw new BusinessException(412,
                    "该模型存在上线风险，确认仍要激活请再次提交（force=true）",
                    Map.of("requireForce", true, "warnings", gateWarnings));
        }

        // 同范围（合法 Final Fusion）先清零 is_default，再置目标为 1，保证唯一激活
        transactionTemplate.executeWithoutResult(tx -> {
            modelInfoMapper.update(null, new LambdaUpdateWrapper<ModelInfo>()
                    .set(ModelInfo::getIsDefault, 0)
                    .eq(ModelInfo::getModelType, MODEL_TYPE_FUSION)
                    .in(ModelInfo::getModelCode, FusionModelResolver.FINAL_FUSION_CODES));
            ModelInfo patch = new ModelInfo();
            patch.setId(id);
            patch.setIsDefault(1);
            modelInfoMapper.updateById(patch);
        });
        log.info("模型激活成功 modelId={} code={} force={} bypassedWarnings={}",
                id, info.getModelCode(), force, gateWarnings.size());
        return getById(id);
    }

    /**
     * 激活上线门禁检查：
     * - 训练样本少于 30：评估结果可能不稳定；
     * - F1 缺失或 ≈ 0 / 精确率或召回率为 0：基本无缺陷识别能力；
     * - ROC AUC 缺失或低于 0.60：区分度接近随机猜测。
     * 返回非空风险描述列表时，非 force 激活应被 412 拦下要求二次确认。
     */
    private List<String> activateGateWarnings(ModelInfo info) {
        List<String> warnings = new ArrayList<>();
        if (info.getTrainSamples() == null) {
            warnings.add("训练样本数缺失，无法评估模型可信度");
        } else if (info.getTrainSamples() < GATE_MIN_TRAIN_SAMPLES) {
            warnings.add("训练样本仅 " + info.getTrainSamples()
                    + " 条（少于 " + GATE_MIN_TRAIN_SAMPLES + " 条），指标可能不稳定");
        }
        java.math.BigDecimal f1 = info.getF1Score();
        java.math.BigDecimal precision = info.getPrecisionScore();
        java.math.BigDecimal recall = info.getRecallScore();
        if (f1 == null) {
            warnings.add("缺少 F1 指标");
        } else if (f1.compareTo(GATE_MIN_F1) < 0) {
            warnings.add("F1=" + f1.stripTrailingZeros().toPlainString()
                    + "，模型几乎无缺陷识别能力");
        }
        if (precision != null && precision.signum() == 0) {
            warnings.add("精确率为 0，激活后不会给出任何缺陷预警");
        }
        if (recall != null && recall.signum() == 0) {
            warnings.add("召回率为 0，模型无法识别任何缺陷样本");
        }
        java.math.BigDecimal auc = info.getRocAuc();
        if (auc == null) {
            warnings.add("缺少 ROC AUC 指标");
        } else if (auc.compareTo(GATE_MIN_ROC_AUC) < 0) {
            warnings.add("ROC AUC=" + auc.stripTrailingZeros().toPlainString()
                    + "（低于 " + GATE_MIN_ROC_AUC.stripTrailingZeros().toPlainString()
                    + "），区分度接近随机猜测");
        }
        return warnings;
    }

    @Override
    public ModelVO enable(Long id) {
        ModelInfo info = requireModel(id);
        if (STATUS_ENABLED.equals(info.getStatus())) {
            throw new BusinessException(400, "模型已处于启用状态，无需重复启用");
        }
        updateStatus(id, STATUS_ENABLED);
        log.info("模型启用 modelId={} code={}", id, info.getModelCode());
        return getById(id);
    }

    @Override
    public ModelVO disable(Long id) {
        ModelInfo info = requireModel(id);
        if (!STATUS_ENABLED.equals(info.getStatus())) {
            throw new BusinessException(400, "模型已处于停用状态，无需重复停用");
        }
        if (id.equals(currentActiveModelId())) {
            throw new BusinessException(400, "该模型为当前线上激活模型，不可停用；请先激活其他可用模型");
        }
        updateStatus(id, 0);
        log.info("模型停用 modelId={} code={}", id, info.getModelCode());
        return getById(id);
    }

    @Override
    public void delete(Long id) {
        ModelInfo info = requireModel(id);
        if (id.equals(currentActiveModelId())) {
            throw new BusinessException(400, "该模型为当前线上激活模型，不可删除；请先激活其他模型");
        }
        Long refCount = predictionResultMapper.selectCount(new LambdaQueryWrapper<PredictionResult>()
                .eq(PredictionResult::getModelId, id));
        if (refCount != null && refCount > 0) {
            throw new BusinessException(400,
                    "该模型已被 " + refCount + " 条预测记录引用，无法删除，请改用停用");
        }
        modelInfoMapper.deleteById(id);
        recordDeleteSnapshot(info);
        log.info("模型已物理删除 modelId={} code={}", id, info.getModelCode());
    }

    /**
     * 删除后落一条含模型元数据快照的审计记录，保证删除行为可追溯。
     * 说明：行本身物理删除——model_info 无 is_deleted 列，且
     * uk_model_code_version 唯一键使得逻辑删除需要 DDL 迁移配合；
     * 被预测引用/激活中的模型已在此前被拦截，完整性有保障。
     */
    private void recordDeleteSnapshot(ModelInfo info) {
        try {
            Map<String, Object> snapshot = new LinkedHashMap<>();
            snapshot.put("id", info.getId());
            snapshot.put("modelCode", info.getModelCode());
            snapshot.put("modelName", info.getModelName());
            snapshot.put("modelType", info.getModelType());
            snapshot.put("modelVersion", info.getModelVersion());
            snapshot.put("framework", info.getFramework());
            snapshot.put("filePath", info.getFilePath());
            snapshot.put("trainDataset", info.getTrainDataset());
            snapshot.put("trainSamples", info.getTrainSamples());
            snapshot.put("precisionScore", info.getPrecisionScore());
            snapshot.put("recallScore", info.getRecallScore());
            snapshot.put("f1Score", info.getF1Score());
            snapshot.put("rocAuc", info.getRocAuc());
            snapshot.put("prAuc", info.getPrAuc());
            snapshot.put("isDefault", info.getIsDefault());
            snapshot.put("status", info.getStatus());
            snapshot.put("description", info.getDescription());
            SysOperationLog entity = new SysOperationLog();
            entity.setOperation("MODEL_DELETE");
            entity.setModule("MODEL");
            entity.setBizId(String.valueOf(info.getId()));
            entity.setRequestMethod("DELETE");
            entity.setRequestUri("/api/models/" + info.getId());
            entity.setRequestParams(objectMapper.writeValueAsString(snapshot));
            entity.setResultStatus("SUCCESS");
            entity.setOperationTime(LocalDateTime.now());
            try {
                LoginUser current = SecurityUtils.getCurrentUser();
                if (current != null) {
                    entity.setUserId(current.getUserId());
                    entity.setUsername(current.getUsername());
                }
            } catch (Exception ignored) {
                // 无登录上下文（如系统任务触发）时审计行留空操作人
            }
            operationLogService.record(entity);
        } catch (Exception e) {
            log.warn("模型删除快照审计失败 modelId={} reason={}", info.getId(), e.getMessage());
        }
    }

    @Override
    public String startFusionTrain() {
        try {
            String taskId = engineFusionTrainClient.startTrain();
            log.info("Final Fusion 后台训练已启动 taskId={}", taskId);
            return taskId;
        } catch (EngineFusionTrainClient.EngineFusionException e) {
            log.warn("Final Fusion 训练启动失败：{}", e.getMessage());
            throw new BusinessException("Final Fusion 训练启动失败：" + e.getMessage());
        }
    }

    @Override
    public FusionTrainTaskVO getFusionTrainTask(String taskId) {
        if (!StringUtils.hasText(taskId)) {
            throw new BusinessException(400, "训练任务 id 不能为空");
        }
        try {
            return toFusionTaskVO(engineFusionTrainClient.getTask(taskId.trim()));
        } catch (EngineFusionTrainClient.EngineFusionException e) {
            log.warn("Final Fusion 训练任务查询失败 taskId={} reason={}", taskId, e.getMessage());
            // 引擎明确提示"任务不存在"时返回 404，其余按业务错误透传原因
            if (e.getMessage() != null && e.getMessage().contains("不存在")) {
                throw new BusinessException(404, e.getMessage());
            }
            throw new BusinessException("Final Fusion 训练任务查询失败：" + e.getMessage());
        }
    }

    private FusionTrainTaskVO toFusionTaskVO(EngineFusionTask t) {
        List<FusionTrainTaskVO.Step> steps = t.steps() == null ? List.of()
                : t.steps().stream()
                        .map((Step s) -> new FusionTrainTaskVO.Step(
                                s.key(), s.label(), s.status()))
                        .collect(Collectors.toList());
        return new FusionTrainTaskVO(
                t.taskId(), t.status(), t.stage(), t.percent(), t.message(),
                steps, t.stats(), t.result(), t.error(),
                t.startedAt(), t.updatedAt(), t.finishedAt());
    }

    // ---------------------------------------------------------------
    // 内部方法
    // ---------------------------------------------------------------

    private ModelInfo requireModel(Long id) {
        ModelInfo info = modelInfoMapper.selectById(id);
        if (info == null) {
            throw new BusinessException(404, "模型不存在或已被删除");
        }
        return info;
    }

    private Long currentActiveModelId() {
        ModelInfo active = fusionModelResolver.resolveDefault();
        return active == null ? null : active.getId();
    }

    private void updateStatus(Long id, Integer status) {
        ModelInfo patch = new ModelInfo();
        patch.setId(id);
        patch.setStatus(status);
        modelInfoMapper.updateById(patch);
    }

    /** 一次性加载全部被 prediction_result 引用的 model_id（DISTINCT 去重单列，避免全表拉取）。 */
    private Set<Long> loadReferencedModelIds() {
        List<Object> ids = predictionResultMapper.selectObjs(
                new QueryWrapper<PredictionResult>().select("DISTINCT model_id"));
        return ids.stream()
                .filter(java.util.Objects::nonNull)
                .map(v -> ((Number) v).longValue())
                .collect(Collectors.toSet());
    }

    /** 训练上下文：样本只组装一次，保证三组实验数据一致 */
    private record TrainContext(List<TrainingSampleDTO> samples, String featureVersion,
                                double testSize, int randomState, String featureGroup,
                                String splitMethod) {
    }

    private TrainContext prepare(ModelTrainRequestDTO request) {
        String featureVersion = request != null && StringUtils.hasText(request.getFeatureVersion())
                ? request.getFeatureVersion().trim() : DEFAULT_FEATURE_VERSION;
        double testSize = request != null && request.getTestSize() != null
                ? request.getTestSize() : DEFAULT_TEST_SIZE;
        int randomState = request != null && request.getRandomState() != null
                ? request.getRandomState() : DEFAULT_RANDOM_STATE;
        String group = request != null && StringUtils.hasText(request.getFeatureGroup())
                ? request.getFeatureGroup().trim().toUpperCase() : DEFAULT_FEATURE_GROUP;
        if (!GROUP_MODELS.containsKey(group)) {
            throw new BusinessException(400, "训练失败：未知特征组 " + group + "（可选 CODE/HISTORY/FUSION）");
        }
        String splitMethod = request != null && StringUtils.hasText(request.getSplitMethod())
                ? request.getSplitMethod().trim().toUpperCase() : DEFAULT_SPLIT_METHOD;
        if (!"TIME_BASED".equals(splitMethod) && !"STRATIFIED_RANDOM".equals(splitMethod)) {
            throw new BusinessException(400, "训练失败：未知划分方式 " + splitMethod + "（可选 TIME_BASED/STRATIFIED_RANDOM）");
        }

        List<TrainingSampleDTO> samples = buildSamples(featureVersion);
        checkSamples(samples);
        log.info("训练数据就绪 featureVersion={} group={} split={} samples={} testSize={} randomState={}",
                featureVersion, group, splitMethod, samples.size(), testSize, randomState);
        return new TrainContext(samples, featureVersion, testSize, randomState, group, splitMethod);
    }

    private EngineTrainResult callEngine(TrainContext ctx, String featureGroup,
                                         String[] codeName, String modelVersion) {
        try {
            return engineModelClient.train(new ModelTrainDTO(
                    codeName[0], ctx.featureVersion(), modelVersion, ctx.testSize(),
                    ctx.randomState(), featureGroup, ctx.splitMethod(), ctx.samples()));
        } catch (EngineModelClient.EngineModelException e) {
            log.warn("模型训练失败 modelCode={} version={} reason={}", codeName[0], modelVersion, e.getMessage());
            throw new BusinessException("模型训练失败：" + e.getMessage());
        }
    }

    /**
     * 已治理标注 Commit（label_source 非空）× feature_data 组装样本。
     * label_source 为空的临时标签与 NULL 标签一律排除并计数。
     */
    private List<TrainingSampleDTO> buildSamples(String featureVersion) {
        List<CommitInfo> governed = commitInfoMapper.selectList(new LambdaQueryWrapper<CommitInfo>()
                .isNotNull(CommitInfo::getDefectLabel)
                .isNotNull(CommitInfo::getLabelSource));
        int temporary = Math.toIntExact(commitInfoMapper.selectCount(new LambdaQueryWrapper<CommitInfo>()
                .isNotNull(CommitInfo::getDefectLabel)
                .isNull(CommitInfo::getLabelSource)));
        if (temporary > 0) {
            log.warn("检测到 {} 条临时测试标签（label_source 为空），已排除出训练集", temporary);
        }

        if (governed.isEmpty()) {
            return new ArrayList<>();
        }
        // 一次性批量取回全部已标注 Commit 的特征数据，避免逐 Commit selectOne 的 N+1 查询
        Map<Long, FeatureData> featureByCommitId = featureDataMapper.selectList(
                new LambdaQueryWrapper<FeatureData>()
                        .in(FeatureData::getCommitId, governed.stream()
                                .map(CommitInfo::getId).collect(Collectors.toList()))
                        .eq(FeatureData::getFeatureVersion, featureVersion))
                .stream()
                .collect(Collectors.toMap(FeatureData::getCommitId, f -> f, (a, b) -> a));

        List<TrainingSampleDTO> samples = new ArrayList<>();
        int missingFeature = 0;
        for (CommitInfo commit : governed) {
            FeatureData feature = featureByCommitId.get(commit.getId());
            if (feature == null) {
                missingFeature++;
                continue;
            }
            samples.add(new TrainingSampleDTO(
                    commit.getId(),
                    commit.getCommitTime() == null ? null
                            : commit.getCommitTime().atZone(ZoneId.systemDefault()).toEpochSecond(),
                    commit.getDefectLabel(),
                    feature.getLa(), feature.getLd(), feature.getLtLoc(),
                    feature.getNf(), feature.getNd(), feature.getNs(),
                    feature.getEntropy(), feature.getNuc(), feature.getAge(),
                    feature.getNdev(), feature.getExp(), feature.getRexp(),
                    feature.getSexp(), feature.getComplexity(), feature.getMethodCount()));
        }
        if (missingFeature > 0) {
            log.warn("部分已标注 Commit 缺少 feature_data，已跳过 missingFeature={}", missingFeature);
        }
        return samples;
    }

    /**
     * 训练前数据校验：至少存在已标注数据、同时存在正负样本。
     */
    private void checkSamples(List<TrainingSampleDTO> samples) {
        if (samples.isEmpty()) {
            throw new BusinessException(400, "训练失败：有效标注样本不足（无含合法 label_source 标签且含特征数据的 Commit），"
                    + "请管理员先在「项目详情 → 缺陷标注」完成 SZZ 标注");
        }
        long positive = samples.stream().filter(s -> Integer.valueOf(1).equals(s.label())).count();
        long negative = samples.stream().filter(s -> Integer.valueOf(0).equals(s.label())).count();
        if (positive == 0 || negative == 0) {
            String hint = positive == 0
                    ? "当前没有缺陷正样本（defect_label=1），请先在「项目详情 → 缺陷标注」运行 SZZ 并审核写入"
                    : "当前没有正常负样本（defect_label=0），请先同步并标注正常 Commit";
            throw new BusinessException(400,
                    String.format("训练失败：缺少正样本或负样本（positive=%d, negative=%d）。%s",
                            positive, negative, hint));
        }
    }

    /**
     * 依据 model_info 现有版本号计算下一个版本（v1, v2, ...），按 model_code 独立递增。
     *
     * <p>删除为物理删除，行消失会让版本号被复用（并覆盖 Engine 侧同名模型文件）；
     * 故同时取「现存行最大版本」与「MODEL_DELETE 审计快照中最大版本」的较大者 +1，
     * 保证版本号单调不减、绝不复用。</p>
     */
    private String nextModelVersion(String modelCode) {
        List<String> versions = modelInfoMapper.selectList(new LambdaQueryWrapper<ModelInfo>()
                        .eq(ModelInfo::getModelCode, modelCode)
                        .select(ModelInfo::getModelVersion))
                .stream().map(ModelInfo::getModelVersion).toList();
        int max = versions.stream()
                .map(VERSION_PATTERN::matcher)
                .filter(Matcher::matches)
                .mapToInt(m -> Integer.parseInt(m.group(1)))
                .max().orElse(0);
        Integer deletedMax = sysOperationLogMapper.selectMaxDeletedModelVersion(modelCode);
        if (deletedMax != null && deletedMax > max) {
            max = deletedMax;
        }
        return "v" + (max + 1);
    }

    /**
     * 写入 model_info（事务内调用）。
     */
    private Long insertModelInfo(EngineTrainResult result, String featureVersion) {
        EngineTrainMetrics metrics = result.metrics();
        ModelInfo info = new ModelInfo();
        info.setModelName(GROUP_MODELS.getOrDefault(result.featureGroup(),
                        new String[]{result.modelCode(), result.modelCode()})[1]);
        info.setModelCode(result.modelCode());
        info.setModelType("BASELINE");
        info.setModelVersion(result.modelVersion());
        info.setFramework(result.framework() == null ? "XGBoost" : result.framework());
        info.setFilePath(result.modelFilePath());
        info.setTrainDataset("commit_info+feature_data(" + featureVersion + ")");
        info.setTrainSamples(result.trainSamples());
        info.setTrainTime(LocalDateTime.now());
        if (metrics != null) {
            info.setPrecisionScore(toDecimal(metrics.precision()));
            info.setRecallScore(toDecimal(metrics.recall()));
            info.setF1Score(toDecimal(metrics.f1()));
            info.setRocAuc(toDecimal(metrics.rocAuc()));
            info.setPrAuc(toDecimal(metrics.prAuc()));
        }
        info.setIsDefault(0);
        info.setStatus(1);
        info.setDescription(buildDescription(result, featureVersion));
        modelInfoMapper.insert(info);
        return info.getId();
    }

    private String buildDescription(EngineTrainResult result, String featureVersion) {
        EngineTrainMetrics metrics = result.metrics();
        StringBuilder sb = new StringBuilder();
        sb.append("XGBoost 二分类基线（n_estimators=200, max_depth=6, lr=0.1, ")
                .append("scale_pos_weight=按训练集正负比加权, random_state=42）。")
                .append("特征组：").append(result.featureGroup())
                .append("；划分：").append(result.splitMethod())
                .append("；特征版本：").append(featureVersion)
                .append("；训练样本：").append(result.trainSamples())
                .append("；测试样本：").append(result.testSamples())
                .append("；正样本：").append(result.positiveSamples())
                .append("；负样本：").append(result.negativeSamples());
        if (metrics != null) {
            sb.append("；accuracy=").append(fmt(metrics.accuracy()))
                    .append(", roc_auc=").append(fmt(metrics.rocAuc()))
                    .append(", pr_auc=").append(fmt(metrics.prAuc()));
            if (StringUtils.hasText(metrics.metricNote())) {
                sb.append("（").append(metrics.metricNote()).append("）");
            }
        }
        return sb.toString();
    }

    /**
     * 组装本次对比实验的完整 payload 并调用 Engine 导出
     * results/baseline_experiment.json 与 baseline_experiment.csv。
     * 仅作结果留存，任何异常都只记录告警，不向调用方传播。
     */
    private void exportExperimentResult(TrainContext ctx, List<String> versions,
                                        List<EngineTrainResult> results) {
        try {
            // 训练/对比实验为 ADMIN-only 路径，实验结果留存使用全量标签统计
            LabelStatsVO stats = labelService.stats(null);
            Map<String, Object> payload = new LinkedHashMap<>();

            Map<String, Object> labelStatistics = new LinkedHashMap<>();
            labelStatistics.put("total", stats.total());
            labelStatistics.put("labeled", stats.labeled());
            labelStatistics.put("unlabeled", stats.unlabeled());
            labelStatistics.put("positive", stats.positive());
            labelStatistics.put("negative", stats.negative());
            labelStatistics.put("temporary", stats.temporary());
            labelStatistics.put("bySource", stats.bySource());
            payload.put("labelStatistics", labelStatistics);

            long positive = ctx.samples().stream()
                    .filter(s -> Integer.valueOf(1).equals(s.label())).count();
            long negative = ctx.samples().stream()
                    .filter(s -> Integer.valueOf(0).equals(s.label())).count();
            Map<String, Object> datasetStatistics = new LinkedHashMap<>();
            datasetStatistics.put("samples", ctx.samples().size());
            datasetStatistics.put("positive", positive);
            datasetStatistics.put("negative", negative);
            datasetStatistics.put("positiveRatio", ctx.samples().isEmpty()
                    ? null : round4((double) positive / ctx.samples().size()));
            datasetStatistics.put("featureVersion", ctx.featureVersion());
            payload.put("datasetStatistics", datasetStatistics);

            EngineTrainResult first = results.get(0);
            Map<String, Object> splitStrategy = new LinkedHashMap<>();
            splitStrategy.put("method", first.splitMethod());
            splitStrategy.put("description", "TIME_BASED".equals(first.splitMethod())
                    ? "按 Commit 时间升序排列，较早80%为训练集，较晚20%为测试集，防止未来数据泄漏"
                    : "分层随机划分，训练/测试集保持一致的正负样本比例");
            splitStrategy.put("trainSize", first.trainSamples());
            splitStrategy.put("testSize", first.testSamples());
            payload.put("splitStrategy", splitStrategy);

            payload.put("featureVersion", ctx.featureVersion());
            payload.put("randomState", ctx.randomState());
            payload.put("testSize", ctx.testSize());
            payload.put("runTime", LocalDateTime.now()
                    .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")));

            List<Map<String, Object>> models = new ArrayList<>();
            for (int i = 0; i < results.size(); i++) {
                EngineTrainResult r = results.get(i);
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("modelCode", r.modelCode());
                item.put("featureGroup", r.featureGroup());
                item.put("featureVersion", ctx.featureVersion());
                item.put("modelVersion", versions.get(i));
                item.put("splitMethod", r.splitMethod());
                item.put("trainSamples", r.trainSamples());
                item.put("testSamples", r.testSamples());
                item.put("positive", r.positiveSamples());
                item.put("negative", r.negativeSamples());
                item.put("metrics", metricsMap(r.metrics()));
                item.put("modelFilePath", r.modelFilePath());
                item.put("trainTimeMs", r.trainTimeMs());
                models.add(item);
            }
            payload.put("models", models);

            engineModelClient.exportResult(payload);
            log.info("实验结果已导出 results/baseline_experiment.json|csv models={}", models.size());
        } catch (Exception e) {
            log.warn("实验结果导出失败（不影响训练主流程）：{}", e.getMessage());
        }
    }

    private Map<String, Object> metricsMap(EngineTrainMetrics m) {
        Map<String, Object> metrics = new LinkedHashMap<>();
        if (m == null) {
            return metrics;
        }
        metrics.put("accuracy", m.accuracy());
        metrics.put("precision", m.precision());
        metrics.put("recall", m.recall());
        metrics.put("f1", m.f1());
        metrics.put("rocAuc", m.rocAuc());
        metrics.put("prAuc", m.prAuc());
        metrics.put("confusionMatrix", m.confusionMatrix());
        return metrics;
    }

    private static double round4(double value) {
        return BigDecimal.valueOf(value).setScale(4, java.math.RoundingMode.HALF_UP).doubleValue();
    }

    private ModelVO getById(Long id) {
        ModelInfo info = modelInfoMapper.selectById(id);
        if (info == null) {
            throw new BusinessException(404, "模型不存在或已被删除");
        }
        return toRichVO(info, currentActiveModelId(), loadReferencedModelIds());
    }

    private ModelVO toRichVO(ModelInfo info, Long activeId, Set<Long> referencedIds) {
        ModelVO vo = toVO(info);
        vo.setIsActivated(activeId != null && activeId.equals(info.getId()));
        vo.setReferenced(referencedIds.contains(info.getId()));
        // 文件存在性仅对可激活的 Final Fusion 候选有意义，其余模型跳过磁盘探测（减少列表 IO）
        boolean activationCandidate = MODEL_TYPE_FUSION.equals(info.getModelType())
                && FusionModelResolver.FINAL_FUSION_CODES.contains(info.getModelCode());
        vo.setFileExists(!activationCandidate || fusionModelResolver.modelFileExists(info));
        // 模型文件绝对路径属服务器内部信息：仅 ADMIN 可见，普通用户脱敏
        if (!SecurityUtils.isAdmin()) {
            vo.setFilePath(null);
        }
        return vo;
    }

    private ModelVO toVO(ModelInfo info) {
        ModelVO vo = new ModelVO();
        vo.setId(info.getId());
        vo.setModelName(info.getModelName());
        vo.setModelCode(info.getModelCode());
        vo.setModelType(info.getModelType());
        vo.setModelVersion(info.getModelVersion());
        vo.setFramework(info.getFramework());
        vo.setFilePath(info.getFilePath());
        vo.setTrainDataset(info.getTrainDataset());
        vo.setTrainSamples(info.getTrainSamples());
        vo.setTrainTime(info.getTrainTime());
        vo.setPrecisionScore(info.getPrecisionScore());
        vo.setRecallScore(info.getRecallScore());
        vo.setF1Score(info.getF1Score());
        vo.setRocAuc(info.getRocAuc());
        vo.setPrAuc(info.getPrAuc());
        vo.setIsDefault(info.getIsDefault());
        vo.setStatus(info.getStatus());
        vo.setDescription(info.getDescription());
        vo.setCreateTime(info.getCreateTime());
        vo.setUpdateTime(info.getUpdateTime());
        return vo;
    }

    private static BigDecimal toDecimal(Double value) {
        return value == null ? null : BigDecimal.valueOf(value).setScale(6, java.math.RoundingMode.HALF_UP);
    }

    private static String fmt(Double value) {
        return value == null ? "N/A" : String.format("%.4f", value);
    }
}
