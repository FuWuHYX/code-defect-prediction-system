package com.codedefect.server.service.impl;

import cn.hutool.core.bean.BeanUtil;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.codedefect.server.common.PageResult;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.mapper.SysOperationLogMapper;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.security.SecurityUtils;
import com.codedefect.server.service.OperationLogService;
import com.codedefect.server.vo.OperationLogVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 操作审计日志服务实现。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class OperationLogServiceImpl implements OperationLogService {

    /** 分页最大单页条数，防止恶意大页查询 */
    private static final long MAX_PAGE_SIZE = 100L;
    /** 导出上限 */
    public static final int EXPORT_MAX_ROWS = 50_000;

    private final SysOperationLogMapper operationLogMapper;

    @Override
    public void record(SysOperationLog entity) {
        if (entity == null) {
            return;
        }
        try {
            if (entity.getOperationTime() == null) {
                entity.setOperationTime(LocalDateTime.now());
            }
            if (!StringUtils.hasText(entity.getResultStatus())) {
                entity.setResultStatus("SUCCESS");
            }
            operationLogMapper.insert(entity);
        } catch (Exception e) {
            // 审计落库失败绝不影响主业务
            log.warn("操作审计日志落库失败 operation={} uri={} reason={}",
                    entity.getOperation(), entity.getRequestUri(), e.getMessage());
        }
    }

    @Override
    public PageResult<OperationLogVO> page(Long page,
                                           Long size,
                                           String username,
                                           String operation,
                                           String module,
                                           String resultStatus,
                                           Long projectId,
                                           LocalDateTime startTime,
                                           LocalDateTime endTime) {
        long pageNo = page == null || page < 1 ? 1 : page;
        long pageSize = size == null || size < 1 ? 10 : Math.min(size, MAX_PAGE_SIZE);

        Page<SysOperationLog> result = operationLogMapper.selectPage(
                new Page<>(pageNo, pageSize),
                buildWrapper(username, operation, module, resultStatus, projectId, startTime, endTime));
        List<OperationLogVO> records = BeanUtil.copyToList(result.getRecords(), OperationLogVO.class);
        return new PageResult<>(result.getCurrent(), result.getSize(), result.getTotal(), result.getPages(), records);
    }

    @Override
    public List<OperationLogVO> listForExport(String username,
                                              String operation,
                                              String module,
                                              String resultStatus,
                                              Long projectId,
                                              LocalDateTime startTime,
                                              LocalDateTime endTime,
                                              int maxRows) {
        int limit = Math.min(Math.max(maxRows, 1), EXPORT_MAX_ROWS);
        LambdaQueryWrapper<SysOperationLog> wrapper = buildWrapper(
                username, operation, module, resultStatus, projectId, startTime, endTime);
        wrapper.last("LIMIT " + limit);
        return BeanUtil.copyToList(operationLogMapper.selectList(wrapper), OperationLogVO.class);
    }

    private LambdaQueryWrapper<SysOperationLog> buildWrapper(String username,
                                                             String operation,
                                                             String module,
                                                             String resultStatus,
                                                             Long projectId,
                                                             LocalDateTime startTime,
                                                             LocalDateTime endTime) {
        // 数据权限收口：普通用户强制只能查自己的日志，其传入的 username 条件直接忽略，
        // 防止通过篡改查询参数越权查看他人操作；ADMIN 可按用户名模糊检索所有人。
        LoginUser currentUser = SecurityUtils.getCurrentUser();
        Long forcedUserId = null;
        String effectiveUsername = username;
        if (!LoginUser.ROLE_ADMIN.equals(currentUser.getRole())) {
            forcedUserId = currentUser.getUserId();
            effectiveUsername = null;
        }

        LambdaQueryWrapper<SysOperationLog> wrapper = new LambdaQueryWrapper<>();
        wrapper.eq(forcedUserId != null, SysOperationLog::getUserId, forcedUserId)
                .like(StringUtils.hasText(effectiveUsername),
                        SysOperationLog::getUsername,
                        effectiveUsername == null ? null : effectiveUsername.trim())
                .eq(StringUtils.hasText(operation), SysOperationLog::getOperation,
                        operation == null ? null : operation.trim())
                .eq(StringUtils.hasText(module), SysOperationLog::getModule,
                        module == null ? null : module.trim())
                .eq(StringUtils.hasText(resultStatus), SysOperationLog::getResultStatus,
                        resultStatus == null ? null : resultStatus.trim())
                .eq(projectId != null, SysOperationLog::getProjectId, projectId)
                .ge(startTime != null, SysOperationLog::getOperationTime, startTime)
                .le(endTime != null, SysOperationLog::getOperationTime, endTime)
                .orderByDesc(SysOperationLog::getId);
        return wrapper;
    }
}
