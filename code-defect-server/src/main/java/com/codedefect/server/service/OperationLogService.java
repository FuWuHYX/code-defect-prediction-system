package com.codedefect.server.service;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.vo.OperationLogVO;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 操作审计日志：安全落库、条件分页、导出查询。
 */
public interface OperationLogService {

    /**
     * 安全落库：任何异常仅 warn，不影响主业务流程。
     */
    void record(SysOperationLog entity);

    /**
     * 条件分页（按操作时间倒序）。
     */
    PageResult<OperationLogVO> page(Long page,
                                    Long size,
                                    String username,
                                    String operation,
                                    String module,
                                    String resultStatus,
                                    Long projectId,
                                    LocalDateTime startTime,
                                    LocalDateTime endTime);

    /**
     * 按相同筛选条件查询导出数据（上限 maxRows），按操作时间倒序。
     */
    List<OperationLogVO> listForExport(String username,
                                       String operation,
                                       String module,
                                       String resultStatus,
                                       Long projectId,
                                       LocalDateTime startTime,
                                       LocalDateTime endTime,
                                       int maxRows);
}
