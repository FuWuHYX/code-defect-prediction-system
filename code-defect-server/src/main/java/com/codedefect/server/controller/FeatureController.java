package com.codedefect.server.controller;

import com.codedefect.server.common.Result;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.FeatureService;
import com.codedefect.server.service.impl.FeatureServiceImpl;
import com.codedefect.server.vo.FeatureVO;
import jakarta.validation.constraints.NotNull;
import lombok.RequiredArgsConstructor;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Commit 特征相关接口：
 * POST /api/commits/{commitId}/features/extract   提取特征并入库（幂等）
 * GET  /api/commits/{commitId}/features            查询指定版本特征（默认 v1）
 *
 * <p>数据权限：特征跟随 Commit 所属项目，非项目所有者（USER）一律 403。</p>
 */
@RestController
@RequiredArgsConstructor
@Validated
public class FeatureController {

    private final FeatureService featureService;
    private final DataScopeService dataScopeService;

    /**
     * 提取（或重新提取）单个 Commit 的代码特征 + 变更行为特征，写入 feature_data。
     */
    @PostMapping("/api/commits/{commitId}/features/extract")
    public Result<FeatureVO> extractFeatures(
            @PathVariable("commitId") @NotNull(message = "Commit ID不能为空") Long commitId,
            @RequestParam(value = "featureVersion", required = false) String featureVersion) {
        dataScopeService.requireCommitAccess(commitId);
        return Result.success(featureService.extract(
                commitId,
                featureVersion != null && !featureVersion.isBlank()
                        ? featureVersion : FeatureServiceImpl.DEFAULT_FEATURE_VERSION));
    }

    /**
     * 查询当前 Commit 已生成的特征。
     */
    @GetMapping("/api/commits/{commitId}/features")
    public Result<FeatureVO> getFeatures(
            @PathVariable("commitId") @NotNull(message = "Commit ID不能为空") Long commitId,
            @RequestParam(value = "featureVersion", required = false) String featureVersion) {
        dataScopeService.requireCommitAccess(commitId);
        return Result.success(featureService.getByCommit(
                commitId,
                featureVersion != null && !featureVersion.isBlank()
                        ? featureVersion : FeatureServiceImpl.DEFAULT_FEATURE_VERSION));
    }
}
