package com.codedefect.server.audit;

import com.codedefect.server.common.Result;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.service.OperationLogService;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.aspectj.lang.ProceedingJoinPoint;
import org.aspectj.lang.reflect.MethodSignature;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import java.lang.reflect.Method;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link OperationLogAspect} 测试：成功落 SUCCESS 日志并提取业务 ID；
 * 业务异常时落 FAIL 日志且异常原样抛出；敏感参数脱敏。
 */
class OperationLogAspectTest {

    private OperationLogService operationLogService;
    private OperationLogAspect aspect;

    /** 供反射读取注解的样例声明 */
    @SuppressWarnings("unused")
    static class SampleApi {
        @OperationLog(operation = "PREDICT", module = "PREDICTION", bizIdParam = "commitId")
        public Result<SampleData> predict(Long commitId, Integer topN) {
            return null;
        }

        @OperationLog(operation = "LOGIN_SAFE", module = "AUTH")
        public void secret(SampleBody body) {
        }
    }

    static class SampleData {
        public Long getId() {
            return 999L;
        }
    }

    static class SampleBody {
        public String getPassword() {
            return "abcde12345";
        }

        public String getName() {
            return "tester";
        }
    }

    @BeforeEach
    void setUp() {
        operationLogService = mock(OperationLogService.class);
        aspect = new OperationLogAspect(operationLogService, new ObjectMapper());
        SecurityContextHolder.getContext().setAuthentication(
                new UsernamePasswordAuthenticationToken(
                        new LoginUser(7L, "tester", "USER"), null, null));
        ServletRequestAttributes attrs = mock(ServletRequestAttributes.class);
        jakarta.servlet.http.HttpServletRequest request = mock(jakarta.servlet.http.HttpServletRequest.class);
        when(attrs.getRequest()).thenReturn(request);
        when(request.getMethod()).thenReturn("POST");
        when(request.getRequestURI()).thenReturn("/api/predictions/123");
        when(request.getRemoteAddr()).thenReturn("127.0.0.1");
        RequestContextHolder.setRequestAttributes(attrs);
    }

    @AfterEach
    void clear() {
        SecurityContextHolder.clearContext();
        RequestContextHolder.resetRequestAttributes();
    }

    @Test
    @DisplayName("成功路径：记录 SUCCESS、用户、bizId 与返回值 id")
    void successPathRecordsAudit() throws Throwable {
        Method method = SampleApi.class.getMethod("predict", Long.class, Integer.class);
        OperationLog annotation = method.getAnnotation(OperationLog.class);

        ProceedingJoinPoint pjp = mock(ProceedingJoinPoint.class);
        MethodSignature signature = mock(MethodSignature.class);
        when(pjp.getSignature()).thenReturn(signature);
        when(signature.getParameterNames()).thenReturn(new String[]{"commitId", "topN"});
        when(pjp.getArgs()).thenReturn(new Object[]{123L, 10});
        Result<SampleData> result = Result.success(new SampleData());
        when(pjp.proceed()).thenReturn(result);

        aspect.around(pjp, annotation);

        ArgumentCaptor<SysOperationLog> captor = ArgumentCaptor.forClass(SysOperationLog.class);
        verify(operationLogService).record(captor.capture());
        SysOperationLog log = captor.getValue();
        assertEquals("PREDICT", log.getOperation());
        assertEquals("PREDICTION", log.getModule());
        assertEquals("SUCCESS", log.getResultStatus());
        assertEquals(7L, log.getUserId());
        assertEquals("tester", log.getUsername());
        assertEquals("123", log.getBizId());
        assertEquals("POST", log.getRequestMethod());
        assertEquals("/api/predictions/123", log.getRequestUri());
        assertNotNull(log.getCostMs());
    }

    @Test
    @DisplayName("失败路径：落 FAIL 日志且原异常继续抛出")
    void failurePathRethrowsAndRecordsFail() throws Throwable {
        Method method = SampleApi.class.getMethod("predict", Long.class, Integer.class);
        OperationLog annotation = method.getAnnotation(OperationLog.class);

        ProceedingJoinPoint pjp = mock(ProceedingJoinPoint.class);
        MethodSignature signature = mock(MethodSignature.class);
        when(pjp.getSignature()).thenReturn(signature);
        when(signature.getParameterNames()).thenReturn(new String[]{"commitId", "topN"});
        when(pjp.getArgs()).thenReturn(new Object[]{123L, 10});
        IllegalStateException boom = new IllegalStateException("engine down");
        when(pjp.proceed()).thenThrow(boom);

        IllegalStateException thrown = assertThrows(IllegalStateException.class,
                () -> aspect.around(pjp, annotation));
        assertSame(boom, thrown);

        ArgumentCaptor<SysOperationLog> captor = ArgumentCaptor.forClass(SysOperationLog.class);
        verify(operationLogService).record(captor.capture());
        SysOperationLog log = captor.getValue();
        assertEquals("FAIL", log.getResultStatus());
        assertEquals("engine down", log.getErrorMsg());
    }

    @Test
    @DisplayName("参数序列化中密码字段被脱敏")
    void sensitiveArgsAreMasked() throws Throwable {
        Method method = SampleApi.class.getMethod("secret", SampleBody.class);
        OperationLog annotation = method.getAnnotation(OperationLog.class);

        ProceedingJoinPoint pjp = mock(ProceedingJoinPoint.class);
        MethodSignature signature = mock(MethodSignature.class);
        when(pjp.getSignature()).thenReturn(signature);
        when(signature.getParameterNames()).thenReturn(new String[]{"body"});
        when(pjp.getArgs()).thenReturn(new Object[]{new SampleBody()});
        when(pjp.proceed()).thenReturn(null);

        aspect.around(pjp, annotation);

        ArgumentCaptor<SysOperationLog> captor = ArgumentCaptor.forClass(SysOperationLog.class);
        verify(operationLogService).record(captor.capture());
        String params = captor.getValue().getRequestParams();
        assertNotNull(params);
        assertTrue(params.contains("***"), "密码字段应被脱敏: " + params);
        assertTrue(!params.contains("abcde12345"), "不得出现明文密码");
    }
}
