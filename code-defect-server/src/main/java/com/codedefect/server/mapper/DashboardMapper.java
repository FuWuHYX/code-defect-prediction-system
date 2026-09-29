package com.codedefect.server.mapper;

import com.codedefect.server.vo.HighRiskCommitVO;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

/**
 * Dashboard 统计聚合 Mapper（只读，全部由数据库聚合，不拉取全量数据）。
 *
 * 统计口径统一为：当前默认 Final Fusion 模型 + prediction_status=SUCCESS，
 * 由 Service 层解析 modelId 后传入，避免多模型结果重复计数。
 * commit_info / project 为逻辑删除表，手写 SQL 需显式过滤 is_deleted=0。
 *
 * <p>数据权限：{@code projectIds} 为可见项目 ID 集合——
 * ADMIN 传 null（不加项目过滤，全量统计）；USER 传自己的项目 ID 集合
 * （非空，空集合由 Service 层短路返回零值，不进入 SQL）。
 * 集合通过 foreach 参数绑定，不做字符串拼接。</p>
 */
@Mapper
public interface DashboardMapper {

    /** 已分析 Commit 数（去重，默认模型 + SUCCESS + 排除已逻辑删除 Commit） */
    @Select("<script>"
            + "SELECT COUNT(DISTINCT r.commit_id) FROM prediction_result r "
            + "JOIN commit_info c ON c.id = r.commit_id AND c.is_deleted = 0 "
            + "WHERE r.model_id = #{modelId} AND r.prediction_status = 'SUCCESS' "
            + "<if test='projectIds != null'> AND c.project_id IN "
            + "<foreach collection='projectIds' item='pid' open='(' separator=',' close=')'>#{pid}</foreach> "
            + "</if>"
            + "</script>")
    Long countAnalyzedCommits(@Param("modelId") Long modelId,
                              @Param("projectIds") List<Long> projectIds);

    /** 风险等级分布（LOW / MEDIUM / HIGH），返回 risk_level + cnt；排除已逻辑删除 Commit */
    @Select("<script>"
            + "SELECT r.risk_level, COUNT(*) AS cnt FROM prediction_result r "
            + "JOIN commit_info c ON c.id = r.commit_id AND c.is_deleted = 0 "
            + "WHERE r.model_id = #{modelId} AND r.prediction_status = 'SUCCESS' "
            + "AND r.risk_level IS NOT NULL "
            + "<if test='projectIds != null'> AND c.project_id IN "
            + "<foreach collection='projectIds' item='pid' open='(' separator=',' close=')'>#{pid}</foreach> "
            + "</if>"
            + "GROUP BY r.risk_level"
            + "</script>")
    List<Map<String, Object>> selectRiskDistribution(@Param("modelId") Long modelId,
                                                     @Param("projectIds") List<Long> projectIds);

    /** 平均缺陷概率（默认模型 + SUCCESS），无数据返回 NULL；排除已逻辑删除 Commit */
    @Select("<script>"
            + "SELECT AVG(r.defect_probability) FROM prediction_result r "
            + "JOIN commit_info c ON c.id = r.commit_id AND c.is_deleted = 0 "
            + "WHERE r.model_id = #{modelId} AND r.prediction_status = 'SUCCESS' "
            + "<if test='projectIds != null'> AND c.project_id IN "
            + "<foreach collection='projectIds' item='pid' open='(' separator=',' close=')'>#{pid}</foreach> "
            + "</if>"
            + "</script>")
    Double selectAvgDefectProbability(@Param("modelId") Long modelId,
                                      @Param("projectIds") List<Long> projectIds);

    /** 按日聚合预测趋势：stat_date（DATE 类型）/ total / high_risk；排除已逻辑删除 Commit */
    @Select("<script>"
            + "SELECT DATE(r.update_time) AS stat_date, COUNT(*) AS total, "
            + "SUM(CASE WHEN r.risk_level = 'HIGH' THEN 1 ELSE 0 END) AS high_risk "
            + "FROM prediction_result r "
            + "JOIN commit_info c ON c.id = r.commit_id AND c.is_deleted = 0 "
            + "WHERE r.model_id = #{modelId} AND r.prediction_status = 'SUCCESS' "
            + "AND r.update_time >= #{startDate} "
            + "<if test='projectIds != null'> AND c.project_id IN "
            + "<foreach collection='projectIds' item='pid' open='(' separator=',' close=')'>#{pid}</foreach> "
            + "</if>"
            + "GROUP BY DATE(r.update_time) ORDER BY stat_date"
            + "</script>")
    List<Map<String, Object>> selectPredictionTrend(@Param("modelId") Long modelId,
                                                    @Param("startDate") LocalDate startDate,
                                                    @Param("projectIds") List<Long> projectIds);

    /** 最近高风险 Commit（默认模型 + SUCCESS + HIGH，按预测时间倒序） */
    @Select("<script>"
            + "SELECT r.commit_id AS commitId, c.short_hash AS shortHash, "
            + "c.commit_message AS commitMessage, c.commit_time AS commitTime, "
            + "p.project_name AS projectName, r.defect_probability AS defectProbability, "
            + "r.risk_level AS riskLevel "
            + "FROM prediction_result r "
            + "JOIN commit_info c ON c.id = r.commit_id AND c.is_deleted = 0 "
            + "JOIN project p ON p.id = c.project_id AND p.is_deleted = 0 "
            + "WHERE r.model_id = #{modelId} AND r.prediction_status = 'SUCCESS' "
            + "AND r.risk_level = 'HIGH' "
            + "<if test='projectIds != null'> AND c.project_id IN "
            + "<foreach collection='projectIds' item='pid' open='(' separator=',' close=')'>#{pid}</foreach> "
            + "</if>"
            + "ORDER BY r.update_time DESC LIMIT #{limit}"
            + "</script>")
    List<HighRiskCommitVO> selectHighRiskCommits(@Param("modelId") Long modelId,
                                                 @Param("limit") Integer limit,
                                                 @Param("projectIds") List<Long> projectIds);
}
