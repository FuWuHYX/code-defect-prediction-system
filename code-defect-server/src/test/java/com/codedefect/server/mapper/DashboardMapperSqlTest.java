package com.codedefect.server.mapper;

import java.lang.reflect.Method;
import java.util.List;

import org.apache.ibatis.annotations.Select;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Dashboard 统计 SQL 逻辑删除口径守卫测试。
 *
 * commit_info / project 为逻辑删除表，MyBatis-Plus 的 @TableLogic 只对
 * 自动生成的 SQL 生效，DashboardMapper 是手写 @Select，必须显式
 * JOIN commit_info AND c.is_deleted = 0，否则已删除 Commit 的预测结果
 * 仍会被计入风险分布 / 趋势 / 平均概率 / 已分析数量。
 *
 * 本测试直接断言注解中的 SQL 文本，不依赖数据库连接。
 */
class DashboardMapperSqlTest {

    private static final List<String> STATISTIC_METHODS = List.of(
            "countAnalyzedCommits",
            "selectRiskDistribution",
            "selectAvgDefectProbability",
            "selectPredictionTrend",
            "selectHighRiskCommits");

    private String sqlOf(String methodName) {
        for (Method method : DashboardMapper.class.getDeclaredMethods()) {
            if (method.getName().equals(methodName)) {
                Select select = method.getAnnotation(Select.class);
                assertNotNull(select, methodName + " 缺少 @Select 注解");
                return String.join(" ", select.value());
            }
        }
        throw new AssertionError("DashboardMapper 缺少统计方法：" + methodName);
    }

    @Test
    @DisplayName("Dashboard 统计 SQL 全部排除已逻辑删除 Commit")
    void allStatisticsExcludeLogicallyDeletedCommits() {
        for (String methodName : STATISTIC_METHODS) {
            String sql = sqlOf(methodName);
            assertTrue(sql.contains("JOIN commit_info c"),
                    methodName + " 未 JOIN commit_info：" + sql);
            assertTrue(sql.contains("c.is_deleted = 0"),
                    methodName + " 未过滤已逻辑删除 Commit：" + sql);
        }
    }

    @Test
    @DisplayName("已分析数量口径：默认模型 + SUCCESS + COUNT DISTINCT commit_id")
    void analyzedCountKeepsSuccessAndDistinctCommit() {
        String sql = sqlOf("countAnalyzedCommits");

        assertTrue(sql.contains("COUNT(DISTINCT r.commit_id)"), sql);
        assertTrue(sql.contains("r.prediction_status = 'SUCCESS'"), sql);
        assertTrue(sql.contains("r.model_id = #{modelId}"), sql);
    }

    @Test
    @DisplayName("高风险列表口径：SUCCESS + HIGH + 项目未删除")
    void highRiskCommitsKeepsSuccessAndHighRisk() {
        String sql = sqlOf("selectHighRiskCommits");

        assertTrue(sql.contains("r.prediction_status = 'SUCCESS'"), sql);
        assertTrue(sql.contains("r.risk_level = 'HIGH'"), sql);
        assertTrue(sql.contains("p.is_deleted = 0"), sql);
    }

    @Test
    @DisplayName("风险分布不再把 FAILED 行的 NULL 风险等级计入")
    void riskDistributionIgnoresNullRiskLevel() {
        String sql = sqlOf("selectRiskDistribution");

        assertTrue(sql.contains("r.risk_level IS NOT NULL"), sql);
    }
}
