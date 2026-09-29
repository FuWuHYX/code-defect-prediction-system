package com.codedefect.server.service;

import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.mapper.SysOperationLogMapper;
import com.codedefect.server.service.impl.OperationLogServiceImpl;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link OperationLogServiceImpl} 测试：
 * 安全落库补齐默认值；mapper 抛错时吞掉异常不影响主流程（NFR-4）。
 */
class OperationLogServiceImplTest {

    private SysOperationLogMapper mapper;
    private OperationLogServiceImpl service;

    @BeforeEach
    void setUp() {
        mapper = mock(SysOperationLogMapper.class);
        service = new OperationLogServiceImpl(mapper);
    }

    @Test
    @DisplayName("record：补齐时间与 SUCCESS 默认值后插入")
    void recordFillsDefaults() {
        when(mapper.insert(any(SysOperationLog.class))).thenReturn(1);
        SysOperationLog entity = new SysOperationLog();
        entity.setOperation("LOGIN");

        service.record(entity);

        ArgumentCaptor<SysOperationLog> captor = ArgumentCaptor.forClass(SysOperationLog.class);
        verify(mapper).insert(captor.capture());
        SysOperationLog saved = captor.getValue();
        assertNotNull(saved.getOperationTime());
        assertEquals("SUCCESS", saved.getResultStatus());
    }

    @Test
    @DisplayName("record：落库异常被吞掉，不向外抛")
    void recordSwallowsMapperFailure() {
        when(mapper.insert(any(SysOperationLog.class))).thenThrow(new RuntimeException("db gone"));
        SysOperationLog entity = new SysOperationLog();
        entity.setOperation("PREDICT");

        // 不抛异常即通过
        service.record(entity);
        verify(mapper).insert(any(SysOperationLog.class));
    }
}
