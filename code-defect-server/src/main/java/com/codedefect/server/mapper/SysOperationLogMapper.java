package com.codedefect.server.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.codedefect.server.entity.SysOperationLog;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * 操作审计日志 Mapper
 */
public interface SysOperationLogMapper extends BaseMapper<SysOperationLog> {

    /**
     * 查询指定 model_code 已被物理删除的模型中的最大版本号。
     *
     * <p>model_info 无逻辑删除列、删除为物理删除，行被删后其版本号会从
     * {@code nextModelVersion} 的可见集合中消失，导致版本号被复用并覆盖
     * Engine 侧同名模型文件。删除时 {@code recordDeleteSnapshot} 会把
     * modelCode / modelVersion 写入 request_params（JSON），此处从审计快照
     * 中还原历史最大版本，保证版本号单调不减。</p>
     *
     * @return 历史最大版本号（无记录返回 0）
     */
    @Select("SELECT COALESCE(MAX(CAST(SUBSTRING(JSON_UNQUOTE(JSON_EXTRACT(request_params, '$.modelVersion')), 2) AS UNSIGNED)), 0) "
            + "FROM sys_operation_log "
            + "WHERE module = 'MODEL' AND operation = 'MODEL_DELETE' "
            + "AND JSON_UNQUOTE(JSON_EXTRACT(request_params, '$.modelCode')) = #{modelCode}")
    Integer selectMaxDeletedModelVersion(@Param("modelCode") String modelCode);
}
