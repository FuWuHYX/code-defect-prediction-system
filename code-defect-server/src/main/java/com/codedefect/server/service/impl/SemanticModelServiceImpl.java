package com.codedefect.server.service.impl;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.codedefect.server.client.EngineModelClient.EngineTrainMetrics;
import com.codedefect.server.client.EngineModelClient.EngineTrainResult;
import com.codedefect.server.client.EngineSemanticClient;
import com.codedefect.server.dto.ModelTrainRequestDTO;
import com.codedefect.server.dto.SemanticSampleDTO;
import com.codedefect.server.dto.SemanticTrainDTO;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.entity.Project;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ModelInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.mapper.SysOperationLogMapper;
import com.codedefect.server.service.SemanticModelService;
import com.codedefect.server.vo.ModelVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.util.StringUtils;

/**
 * CodeBERT 语义模型 Service 实现。
 *
 * 数据流（与 XGBoost 实验公平对比）：
 *   commit_info（label_source 非空的已治理标签，同一批 64 条）
 *   → SemanticSampleDTO(commitId/commitHash/commitTime/label)
 *   → Engine /api/engine/semantic/train
 *       （本地 Git 构建语义文本 → CodeBERT CLS 768 维向量，文件缓存）
 *       → 同一 TIME_BASED/STRATIFIED_RANDOM 划分 → LogisticRegression
 *   → model_info（model_code=codebert-semantic, model_type=SEMANTIC）。
 *
 * 注意：不改动预置占位模型 codebert_classifier（id=2），训练产物使用独立 model_code。
 * 当前阶段仅支持单一本地仓库的标注样本；多仓库场景明确拒绝，避免跨仓库混训。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class SemanticModelServiceImpl implements SemanticModelService {

    public static final String MODEL_CODE = "codebert-semantic";
    public static final String MODEL_NAME = "CodeBERT Semantic Baseline";
    public static final String MODEL_TYPE = "SEMANTIC";
    public static final String FEATURE_DESC = "commit_info+codebert-embeddings(codebert-base,768d,CLS)";
    private static final String DEFAULT_SPLIT_METHOD = "TIME_BASED";
    private static final double DEFAULT_TEST_SIZE = 0.2;
    private static final int DEFAULT_RANDOM_STATE = 42;
    private static final Pattern VERSION_PATTERN = Pattern.compile("^v(\\d+)$");

    private final CommitInfoMapper commitInfoMapper;
    private final ProjectMapper projectMapper;
    private final ModelInfoMapper modelInfoMapper;
    private final SysOperationLogMapper sysOperationLogMapper;
    private final EngineSemanticClient engineSemanticClient;
    private final TransactionTemplate transactionTemplate;

    /**
     * synchronized：版本号计算（nextModelVersion）、Engine 训练、model_info
     * 插入之间存在窗口，并发训练可能取到相同 model_version 并互相覆盖模型文件；
     * 语义训练本身是重操作，串行化开销可接受（与 ModelServiceImpl 一致）。
     */
    @Override
    public synchronized ModelVO train(ModelTrainRequestDTO request) {
        double testSize = request != null && request.getTestSize() != null
                ? request.getTestSize() : DEFAULT_TEST_SIZE;
        int randomState = request != null && request.getRandomState() != null
                ? request.getRandomState() : DEFAULT_RANDOM_STATE;
        String splitMethod = request != null && StringUtils.hasText(request.getSplitMethod())
                ? request.getSplitMethod().trim().toUpperCase() : DEFAULT_SPLIT_METHOD;
        if (!"TIME_BASED".equals(splitMethod) && !"STRATIFIED_RANDOM".equals(splitMethod)) {
            throw new BusinessException(400, "训练失败：未知划分方式 " + splitMethod
                    + "（可选 TIME_BASED/STRATIFIED_RANDOM）");
        }

        // 1. 已治理标签 Commit（与 XGBoost 训练同一套样本口径），按时间升序便于核对
        List<CommitInfo> commits = commitInfoMapper.selectList(new LambdaQueryWrapper<CommitInfo>()
                .isNotNull(CommitInfo::getDefectLabel)
                .isNotNull(CommitInfo::getLabelSource)
                .orderByAsc(CommitInfo::getCommitTime)
                .orderByAsc(CommitInfo::getId));
        if (commits.isEmpty()) {
            throw new BusinessException(400, "训练失败：有效标注样本不足（无已治理标签的 Commit）");
        }
        long positive = commits.stream().filter(c -> Integer.valueOf(1).equals(c.getDefectLabel())).count();
        long negative = commits.stream().filter(c -> Integer.valueOf(0).equals(c.getDefectLabel())).count();
        if (positive == 0 || negative == 0) {
            throw new BusinessException(400, String.format(
                    "训练失败：缺少正样本或负样本（positive=%d, negative=%d）", positive, negative));
        }

        // 2. 关联项目本地仓库路径：当前阶段要求全部样本来自同一已同步仓库
        List<Long> projectIds = commits.stream().map(CommitInfo::getProjectId).distinct().toList();
        Map<Long, Project> projectMap = projectMapper.selectBatchIds(projectIds).stream()
                .collect(Collectors.toMap(Project::getId, Function.identity()));
        String firstPath = null;
        for (CommitInfo commit : commits) {
            Project project = projectMap.get(commit.getProjectId());
            if (project == null || !StringUtils.hasText(project.getLocalPath())) {
                throw new BusinessException(400,
                        "训练失败：Commit 所属项目未同步本地仓库（projectId=" + commit.getProjectId() + "），请先同步仓库");
            }
            String path = project.getLocalPath().trim();
            if (firstPath == null) {
                firstPath = path;
            } else if (!firstPath.equals(path)) {
                throw new BusinessException(400,
                        "训练失败：当前阶段 CodeBERT 语义模型仅支持同一仓库的标注样本，检测到多个本地仓库："
                                + firstPath + " / " + path);
            }
        }
        final String localPath = firstPath;

        // 3. 组装样本（commitTime 仅用于 TIME_BASED 划分）
        List<SemanticSampleDTO> samples = new ArrayList<>();
        for (CommitInfo commit : commits) {
            samples.add(new SemanticSampleDTO(
                    commit.getId(),
                    commit.getCommitHash(),
                    commit.getCommitTime() == null ? null
                            : commit.getCommitTime().atZone(ZoneId.systemDefault()).toEpochSecond(),
                    commit.getDefectLabel()));
        }

        String modelVersion = nextModelVersion();
        log.info("CodeBERT 语义训练数据就绪 localPath={} split={} samples={} testSize={} randomState={} version={}",
                localPath, splitMethod, samples.size(), testSize, randomState, modelVersion);

        // 4. 调用 Engine（HTTP 在事务外；失败不产生半成品 model_info）
        EngineTrainResult result;
        try {
            result = engineSemanticClient.train(new SemanticTrainDTO(
                    MODEL_CODE, modelVersion, testSize, randomState, splitMethod,
                    localPath, null, false, samples));
        } catch (EngineSemanticClient.EngineSemanticException e) {
            log.warn("CodeBERT 语义模型训练失败 version={} reason={}", modelVersion, e.getMessage());
            throw new BusinessException("CodeBERT 语义模型训练失败：" + e.getMessage());
        }

        Long id = transactionTemplate.execute(status -> insertModelInfo(result, localPath));
        log.info("CodeBERT 语义模型训练完成并入库 modelId={} version={} split={}",
                id, result.modelVersion(), result.splitMethod());
        return getById(id);
    }

    /**
     * 依据 model_info 现有版本号计算 codebert-semantic 的下一个版本（v1, v2, ...）。
     *
     * 同时取已删除模型保存在 sys_operation_log 中的最大版本号（删除快照），
     * 避免删除某版本后重训又拿到已用过的版本号而覆盖/冲突模型文件。
     * 调用方 train 已 synchronized，保证计算-训练-插入串行。
     */
    private String nextModelVersion() {
        List<String> versions = modelInfoMapper.selectList(new LambdaQueryWrapper<ModelInfo>()
                        .eq(ModelInfo::getModelCode, MODEL_CODE)
                        .select(ModelInfo::getModelVersion))
                .stream().map(ModelInfo::getModelVersion).toList();
        int max = versions.stream()
                .map(VERSION_PATTERN::matcher)
                .filter(Matcher::matches)
                .mapToInt(m -> Integer.parseInt(m.group(1)))
                .max().orElse(0);
        Integer deletedMax = sysOperationLogMapper.selectMaxDeletedModelVersion(MODEL_CODE);
        if (deletedMax != null && deletedMax > max) {
            max = deletedMax;
        }
        return "v" + (max + 1);
    }

    /**
     * 写入 model_info（事务内调用）。
     */
    private Long insertModelInfo(EngineTrainResult result, String localPath) {
        EngineTrainMetrics metrics = result.metrics();
        ModelInfo info = new ModelInfo();
        info.setModelName(MODEL_NAME);
        info.setModelCode(MODEL_CODE);
        info.setModelType(MODEL_TYPE);
        info.setModelVersion(result.modelVersion());
        info.setFramework(StringUtils.hasText(result.framework())
                ? result.framework() : "CodeBERT + LogisticRegression");
        info.setFilePath(result.modelFilePath());
        info.setTrainDataset(FEATURE_DESC);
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
        info.setDescription(buildDescription(result, localPath, metrics));
        modelInfoMapper.insert(info);
        return info.getId();
    }

    private String buildDescription(EngineTrainResult result, String localPath,
                                    EngineTrainMetrics metrics) {
        StringBuilder sb = new StringBuilder();
        sb.append("CodeBERT(microsoft/codebert-base) CLS 768维语义向量 + LogisticRegression")
                .append("(class_weight=balanced, C=1.0, random_state=42)。")
                .append("输入=Commit Message+修改文件路径+Git Diff有效代码行（已剥离diff/index/@@等元信息）；")
                .append("Embedding 已按 commitHash 缓存于 Engine data/embeddings；")
                .append("划分：").append(result.splitMethod())
                .append("（与 XGBoost 实验完全相同的样本/标签/划分/随机种子）")
                .append("；仓库：").append(localPath)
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

    private ModelVO getById(Long id) {
        ModelInfo info = modelInfoMapper.selectById(id);
        if (info == null) {
            throw new BusinessException(404, "模型不存在或已被删除");
        }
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
