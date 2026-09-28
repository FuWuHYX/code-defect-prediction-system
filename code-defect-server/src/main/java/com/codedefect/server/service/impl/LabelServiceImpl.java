package com.codedefect.server.service.impl;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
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
    public LabelStatsVO stats() {
        List<CommitInfo> commits = commitInfoMapper.selectList(new LambdaQueryWrapper<CommitInfo>()
                .select(CommitInfo::getId, CommitInfo::getDefectLabel, CommitInfo::getLabelSource));

        long total = commits.size();
        long positive = 0;
        long negative = 0;
        long temporary = 0;
        Map<String, Long> bySource = new LinkedHashMap<>();
        for (CommitInfo commit : commits) {
            Integer label = commit.getDefectLabel();
            String source = commit.getLabelSource();
            if (label != null) {
                if (label == 1) {
                    positive++;
                } else if (label == 0) {
                    negative++;
                }
                if (source == null || source.isBlank()) {
                    temporary++;
                }
            }
            if (source != null && !source.isBlank()) {
                bySource.merge(source, 1L, Long::sum);
            }
        }
        long labeled = positive + negative;
        log.info("标签治理统计：total={} labeled={} positive={} negative={} temporary={} bySource={}",
                total, labeled, positive, negative, temporary, bySource);
        return new LabelStatsVO(total, labeled, total - labeled, positive, negative, temporary, bySource);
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
