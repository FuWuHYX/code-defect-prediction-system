package com.codedefect.server.service;

import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.mapper.ModelInfoMapper;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.List;

/**
 * 默认 Final Fusion 模型解析（Spring 侧唯一实现）。
 *
 * 与 Engine 端 app/fusion/model_resolver.py 使用完全相同的选择规则，
 * 避免 PredictionServiceImpl / DashboardServiceImpl 各写一份导致口径漂移：
 * <ol>
 *   <li>model_type = FUSION</li>
 *   <li>status = 1（启用）</li>
 *   <li>model_code 必须是合法 Final Fusion code（FINAL_FUSION_LR / FINAL_FUSION_XGBOOST）</li>
 *   <li>is_default = 1 优先</li>
 *   <li>否则取 id 最大（最新注册）</li>
 *   <li>模型文件必须存在（相对路径按 engine.model-dir 解析；未配置时按工作目录解析并判定）</li>
 * </ol>
 *
 * 说明：Engine 才是真正的模型加载方，其文件校验是硬约束；Spring 侧这里的
 * 文件校验用于保证 Dashboard 统计与 FAILED 记录指向的 model_id 与 Engine 一致。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class FusionModelResolver {

    /** 合法 Final Fusion 模型 code（与 Engine 常量保持一致）；模型激活仅允许该范围内的模型 */
    public static final List<String> FINAL_FUSION_CODES =
            List.of("FINAL_FUSION_LR", "FINAL_FUSION_XGBOOST");

    private static final String MODEL_TYPE_FUSION = "FUSION";
    private static final Integer STATUS_ENABLED = 1;

    private final ModelInfoMapper modelInfoMapper;

    /**
     * 模型文件根目录（可选）。配置后用于解析相对 file_path；
     * 未配置且 file_path 为相对路径时不做文件存在性判定（避免误判）。
     */
    @Value("${engine.model-dir:}")
    private String engineModelDir;

    /**
     * 解析当前默认 Final Fusion 模型。
     *
     * @return 命中规则的模型；一条都没有时返回 {@code null}
     */
    public ModelInfo resolveDefault() {
        List<ModelInfo> candidates = modelInfoMapper.selectList(
                new LambdaQueryWrapper<ModelInfo>()
                        .eq(ModelInfo::getModelType, MODEL_TYPE_FUSION)
                        .eq(ModelInfo::getStatus, STATUS_ENABLED)
                        .in(ModelInfo::getModelCode, FINAL_FUSION_CODES)
                        .orderByDesc(ModelInfo::getIsDefault)
                        .orderByDesc(ModelInfo::getId));

        ModelInfo chosen = pickFirstExisting(candidates);
        if (chosen != null) {
            warnIfMultipleDefaults(candidates);
            return chosen;
        }

        // 兜底：prediction_result.model_id 有外键约束且 NOT NULL，
        // FAILED 记录需要一个真实存在的 model_id，故放宽到任意启用的 FUSION 模型。
        ModelInfo fallback = modelInfoMapper.selectOne(
                new LambdaQueryWrapper<ModelInfo>()
                        .eq(ModelInfo::getModelType, MODEL_TYPE_FUSION)
                        .eq(ModelInfo::getStatus, STATUS_ENABLED)
                        .orderByDesc(ModelInfo::getIsDefault)
                        .orderByDesc(ModelInfo::getId)
                        .last("LIMIT 1"));
        if (fallback != null) {
            log.warn("未找到文件可用的合法 Final Fusion 模型，兜底使用 model_id={} code={}",
                    fallback.getId(), fallback.getModelCode());
        }
        return fallback;
    }

    /** 按序返回第一个文件存在的模型；文件缺失的候选跳过并告警。 */
    private ModelInfo pickFirstExisting(List<ModelInfo> candidates) {
        if (candidates == null || candidates.isEmpty()) {
            return null;
        }
        for (ModelInfo model : candidates) {
            if (modelFileExists(model)) {
                return model;
            }
        }
        return null;
    }

    /** 多个候选同时 is_default=1 → 打印安全 warning，并使用确定性规则（id 最大者）。 */
    private void warnIfMultipleDefaults(List<ModelInfo> candidates) {
        long defaults = candidates.stream()
                .filter(m -> Integer.valueOf(1).equals(m.getIsDefault()))
                .count();
        if (defaults > 1) {
            log.warn("检测到多个 Final Fusion 模型 is_default=1（count={}），"
                            + "已按 is_default 优先 + id 最新的确定性规则选取，请及时清理冗余默认标记",
                    defaults);
        }
    }

    /**
     * 文件存在性判定（模型激活校验与解析选择共用同一份口径）。
     *
     * <p>绝对路径：直接判断；相对路径：优先按 {@code engine.model-dir} 解析，
     * 未配置时退回 JVM 工作目录（{@code user.dir}）解析。相对路径同样做真实性
     * 判定（缺失返回 false 并告警），避免「相对路径恒为 true」导致文件校验形同虚设。</p>
     */
    public boolean modelFileExists(ModelInfo model) {
        String filePath = model.getFilePath();
        if (!StringUtils.hasText(filePath)) {
            log.warn("model_info id={} file_path 为空，跳过", model.getId());
            return false;
        }
        Path path = Paths.get(filePath);
        Path resolved;
        if (path.isAbsolute()) {
            resolved = path;
        } else if (StringUtils.hasText(engineModelDir)) {
            resolved = Paths.get(engineModelDir).resolve(filePath);
        } else {
            // 未配置 model-dir：退回工作目录解析；解析后仍不存在则判定为缺失
            resolved = Paths.get(System.getProperty("user.dir", ".")).resolve(filePath);
            log.warn("engine.model-dir 未配置，相对路径按工作目录解析：{} -> {}",
                    filePath, resolved);
        }
        if (Files.exists(resolved)) {
            return true;
        }
        log.warn("model_info id={} file_path 不存在，跳过：{}", model.getId(), resolved);
        return false;
    }
}
