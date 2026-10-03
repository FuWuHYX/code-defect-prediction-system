package com.codedefect.server.service.impl;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.service.LabelService;
import com.codedefect.server.vo.LabelStatsVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;

/**
 * 标签治理 Service 实现。
 *
 * 有效标注来源：MANUAL（人工标注）/ DATASET（公开数据集导入）/ SZZ（SZZ 算法标注）。
 * 临时测试标签特征：defect_label 非空且 label_source 为空（如联调阶段的启发式标签）。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class LabelServiceImpl implements LabelService {

    private final CommitInfoMapper commitInfoMapper;

    @Override
    public LabelStatsVO stats(List<Long> visibleProjectIds) {
        // 无任何可见项目：直接返回全零，避免 IN () 空集合查询
        if (visibleProjectIds != null && visibleProjectIds.isEmpty()) {
            return new LabelStatsVO(0L, 0L, 0L, 0L, 0L, 0L, new LinkedHashMap<>());
        }
        // 单条聚合 SQL 完成总量/正/负/临时计数，避免把全表行拉进 JVM 计数。
        // null = ADMIN 全量；非空 = USER 仅统计自己可见项目的 Commit。
        QueryWrapper<CommitInfo> agg = new QueryWrapper<>();
        agg.select("COUNT(*) AS total",
                "COALESCE(SUM(CASE WHEN defect_label = 1 THEN 1 ELSE 0 END), 0) AS positive",
                "COALESCE(SUM(CASE WHEN defect_label = 0 THEN 1 ELSE 0 END), 0) AS negative",
                "COALESCE(SUM(CASE WHEN defect_label IS NOT NULL "
                        + "AND (label_source IS NULL OR label_source = '') THEN 1 ELSE 0 END), 0) AS temporary");
        if (visibleProjectIds != null) {
            agg.in("project_id", visibleProjectIds);
        }
        Map<String, Object> row = commitInfoMapper.selectMaps(agg).stream()
                .findFirst().orElseGet(Map::of);
        long total = asLong(row.get("total"));
        long positive = asLong(row.get("positive"));
        long negative = asLong(row.get("negative"));
        long temporary = asLong(row.get("temporary"));

        // 按有效标签来源分组计数（同样在 DB 侧聚合）
        QueryWrapper<CommitInfo> bySrc = new QueryWrapper<>();
        bySrc.select("label_source AS source", "COUNT(*) AS cnt")
                .isNotNull("label_source")
                .ne("label_source", "")
                .groupBy("label_source");
        if (visibleProjectIds != null) {
            bySrc.in("project_id", visibleProjectIds);
        }
        Map<String, Long> bySource = new LinkedHashMap<>();
        for (Map<String, Object> srcRow : commitInfoMapper.selectMaps(bySrc)) {
            Object source = srcRow.get("source");
            if (source != null && !source.toString().isBlank()) {
                bySource.put(source.toString(), asLong(srcRow.get("cnt")));
            }
        }

        long labeled = positive + negative;
        log.info("标签治理统计：total={} labeled={} positive={} negative={} temporary={} bySource={}",
                total, labeled, positive, negative, temporary, bySource);
        return new LabelStatsVO(total, labeled, total - labeled, positive, negative, temporary, bySource);
    }

    /** COUNT/SUM 在不同 JDBC 驱动下可能返回 Long/BigInteger/BigDecimal，统一转 long。 */
    private static long asLong(Object value) {
        return value instanceof Number number ? number.longValue() : 0L;
    }

    @Override
    public int cleanupTemporary() {
        List<CommitInfo> temporary = commitInfoMapper.selectList(new LambdaQueryWrapper<CommitInfo>()
                .select(CommitInfo::getId)
                .isNotNull(CommitInfo::getDefectLabel)
                .isNull(CommitInfo::getLabelSource));
        if (temporary.isEmpty()) {
            return 0;
        }
        // 逐条置回 NULL（避免整表 UPDATE 误伤，且配合 @TableLogic 精确作用于未删除记录）
        int cleared = 0;
        for (CommitInfo commit : temporary) {
            cleared += commitInfoMapper.update(null, new LambdaUpdateWrapper<CommitInfo>()
                    .set(CommitInfo::getDefectLabel, null)
                    .eq(CommitInfo::getId, commit.getId()));
        }
        log.info("临时测试标签清理完成 cleared={}（不覆盖 MANUAL/DATASET/SZZ 标签）", cleared);
        return cleared;
    }
}
