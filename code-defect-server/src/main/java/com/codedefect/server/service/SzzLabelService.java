package com.codedefect.server.service;

import java.util.Map;

import com.codedefect.server.dto.SzzApplyRequestDTO;
import com.codedefect.server.dto.SzzRunRequestDTO;
import com.codedefect.server.vo.SzzApplyResultVO;
import com.codedefect.server.vo.SzzStartVO;
import com.codedefect.server.vo.SzzTaskVO;

/**
 * SZZ 缺陷标注 Web 化业务服务（ADMIN 专属；项目级调用统一过 DataScope 归属校验）。
 */
public interface SzzLabelService {

    /** 启动项目级 SZZ 分析（引擎后台线程执行，前端轮询任务）。 */
    SzzStartVO startRun(SzzRunRequestDTO request);

    /** 查询 SZZ 分析任务进度。 */
    SzzTaskVO getTask(String taskId);

    /** 查询项目当前活动任务；无活动任务返回 null（409 后前端接续轮询）。 */
    SzzTaskVO getActiveTask(Long projectId);

    /** 查询项目最近运行历史。 */
    Map<String, Object> listRuns(Long projectId, int limit);

    /** 读取候选 / blame 证据 / 审核状态（分页 + 证据条数可调）。 */
    Map<String, Object> listCandidates(Long projectId, String confidence,
            String decision, String keyword, int page, int pageSize,
            int evidenceLimit);

    /** 保存审核决策（review 试算 / apply 写回 SZZ 正样本标签）。 */
    SzzApplyResultVO apply(SzzApplyRequestDTO request);

    /** 项目级标签计数与来源分布。 */
    Map<String, Object> labelStats(Long projectId);
}
