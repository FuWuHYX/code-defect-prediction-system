package com.codedefect.server.audit;

import com.codedefect.server.common.Result;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.security.SecurityUtils;
import com.codedefect.server.service.OperationLogService;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.aspectj.lang.ProceedingJoinPoint;
import org.aspectj.lang.annotation.Around;
import org.aspectj.lang.annotation.Aspect;
import org.aspectj.lang.reflect.MethodSignature;
import org.springframework.expression.Expression;
import org.springframework.expression.spel.standard.SpelExpressionParser;
import org.springframework.expression.spel.support.StandardEvaluationContext;
import org.springframework.stereotype.Component;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;
import org.springframework.web.multipart.MultipartFile;

import java.lang.reflect.Method;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

/**
 * 操作审计切面：环绕带 {@link OperationLog} 注解的 Controller 方法，
 * 统一记录「谁、在何时、从哪个 IP、对什么业务、结果如何、耗时多少」。
 *
 * 设计原则：
 * - 只记录、不干预：业务异常原样抛出，审计落库失败仅 warn；
 * - 敏感参数脱敏（password/token/secret/authorization）；
 * - 长文本截断，防止超字段长度。
 */
@Slf4j
@Aspect
@Component
@RequiredArgsConstructor
public class OperationLogAspect {

    private static final int PARAMS_MAX_LENGTH = 2000;
    private static final int ERROR_MAX_LENGTH = 2000;
    private static final int URI_MAX_LENGTH = 250;
    private static final int UA_MAX_LENGTH = 500;
    private static final int IP_MAX_LENGTH = 50;
    private static final String SUCCESS = "SUCCESS";
    private static final String FAIL = "FAIL";

    /** 敏感字段名（不区分大小写，匹配包含即脱敏） */
    private static final Pattern SENSITIVE_PATTERN = Pattern.compile(
            "(\"[^\"]*(?:password|passwd|token|secret|authorization|credential)[^\"]*\"\\s*:\\s*)\"[^\"]*\"",
            Pattern.CASE_INSENSITIVE);

    private final OperationLogService operationLogService;
    private final ObjectMapper objectMapper;

    /** operation() 内含 # 时按 SpEL 解析（变量为方法参数名，如 #request.mode()） */
    private static final SpelExpressionParser SPEL_PARSER = new SpelExpressionParser();

    @Around("@annotation(operationLog)")
    public Object around(ProceedingJoinPoint pjp, OperationLog operationLog) throws Throwable {
        long start = System.currentTimeMillis();
        SysOperationLog entity = buildBase(operationLog, pjp);
        Object returnedValue;
        try {
            returnedValue = pjp.proceed();
        } catch (Throwable ex) {
            entity.setResultStatus(FAIL);
            entity.setErrorMsg(truncate(ex.getMessage(), ERROR_MAX_LENGTH));
            entity.setCostMs(System.currentTimeMillis() - start);
            operationLogService.record(entity);
            throw ex;
        }
        entity.setResultStatus(SUCCESS);
        entity.setCostMs(System.currentTimeMillis() - start);
        enrichFromReturn(entity, operationLog, returnedValue);
        operationLogService.record(entity);
        return returnedValue;
    }

    private SysOperationLog buildBase(OperationLog annotation, ProceedingJoinPoint pjp) {
        SysOperationLog entity = new SysOperationLog();
        entity.setOperation(resolveOperation(annotation, pjp));
        entity.setModule(annotation.module());
        entity.setResultStatus(SUCCESS);
        entity.setOperationTime(LocalDateTime.now());

        applyCurrentUser(entity);
        applyRequest(entity);
        applyNamedParams(entity, annotation, pjp);
        if (annotation.recordParams()) {
            entity.setRequestParams(serializeArgs(pjp.getArgs()));
        }
        return entity;
    }

    /**
     * 解析操作类型：静态字符串原样使用；含 {@code #} 时视为 SpEL 表达式，
     * 以方法参数名为变量求值（例如 {@code #request?.mode() == 'review'
     * ? 'SZZ_REVIEW' : 'SZZ_APPLY'}），求值失败回退为静态字符串。
     */
    private String resolveOperation(OperationLog annotation, ProceedingJoinPoint pjp) {
        String raw = annotation.operation();
        if (raw == null || !raw.contains("#")) {
            return raw;
        }
        try {
            MethodSignature signature = (MethodSignature) pjp.getSignature();
            String[] names = signature.getParameterNames();
            Object[] args = pjp.getArgs();
            StandardEvaluationContext ctx = new StandardEvaluationContext();
            if (names != null) {
                for (int i = 0; i < names.length; i++) {
                    ctx.setVariable(names[i], args[i]);
                }
            }
            Expression expression = SPEL_PARSER.parseExpression(raw);
            String value = expression.getValue(ctx, String.class);
            return value != null && !value.isBlank() ? value : raw;
        } catch (Exception e) {
            log.warn("审计操作名 SpEL 求值失败，回退字面量 expr={} err={}",
                    raw, e.getMessage());
            return raw;
        }
    }

    private void applyCurrentUser(SysOperationLog entity) {
        try {
            LoginUser user = SecurityUtils.getCurrentUser();
            entity.setUserId(user.getUserId());
            entity.setUsername(user.getUsername());
        } catch (Exception ignored) {
            // 匿名上下文（理论上注解只打在受保护接口），留空即可
        }
    }

    private void applyRequest(SysOperationLog entity) {
        try {
            ServletRequestAttributes attributes =
                    (ServletRequestAttributes) RequestContextHolder.getRequestAttributes();
            if (attributes == null) {
                return;
            }
            HttpServletRequest request = attributes.getRequest();
            entity.setRequestMethod(request.getMethod());
            entity.setRequestUri(truncate(request.getRequestURI(), URI_MAX_LENGTH));
            entity.setIp(truncate(resolveIp(request), IP_MAX_LENGTH));
            entity.setUserAgent(truncate(request.getHeader("User-Agent"), UA_MAX_LENGTH));
        } catch (Exception ignored) {
            // 非 HTTP 上下文调用时忽略
        }
    }

    private void applyNamedParams(SysOperationLog entity, OperationLog annotation, ProceedingJoinPoint pjp) {
        MethodSignature signature = (MethodSignature) pjp.getSignature();
        String[] names = signature.getParameterNames();
        Object[] args = pjp.getArgs();
        if (names == null) {
            return;
        }
        for (int i = 0; i < names.length; i++) {
            if (args[i] instanceof Long || args[i] instanceof Integer || args[i] instanceof String) {
                String value = String.valueOf(args[i]);
                if (!annotation.bizIdParam().isEmpty() && annotation.bizIdParam().equals(names[i])) {
                    entity.setBizId(value);
                }
                if (!annotation.projectIdParam().isEmpty() && annotation.projectIdParam().equals(names[i])) {
                    entity.setProjectId(parseLong(value));
                }
            }
        }
    }

    /** 成功返回后，从 Result.data 反射提取 projectId（如 CommitParseVO） */
    private void enrichFromReturn(SysOperationLog entity, OperationLog annotation, Object returnedValue) {
        if (entity.getProjectId() == null) {
            Object data = returnedValue instanceof Result<?> result ? result.getData() : returnedValue;
            if (data != null) {
                Long projectId = invokeLongGetter(data, "getProjectId");
                if (projectId != null) {
                    entity.setProjectId(projectId);
                }
            }
        }
        if (entity.getBizId() == null) {
            Object data = returnedValue instanceof Result<?> result ? result.getData() : returnedValue;
            if (data != null) {
                Long id = invokeLongGetter(data, "getId");
                if (id != null) {
                    entity.setBizId(String.valueOf(id));
                }
            }
        }
    }

    private Long invokeLongGetter(Object target, String getterName) {
        try {
            Method method = target.getClass().getMethod(getterName);
            Object value = method.invoke(target);
            if (value instanceof Long longValue) {
                return longValue;
            }
            if (value instanceof Number number) {
                return number.longValue();
            }
        } catch (Exception ignored) {
            // 无对应 getter 时忽略
        }
        return null;
    }

    /** 序列化方法参数用于审计：过滤不可序列化对象，敏感值脱敏，超长截断 */
    private String serializeArgs(Object[] args) {
        if (args == null || args.length == 0) {
            return null;
        }
        List<Object> safeArgs = new ArrayList<>();
        for (Object arg : args) {
            if (isIgnorable(arg)) {
                continue;
            }
            safeArgs.add(arg);
        }
        if (safeArgs.isEmpty()) {
            return null;
        }
        try {
            String json = objectMapper.writeValueAsString(safeArgs);
            json = SENSITIVE_PATTERN.matcher(json).replaceAll("$1\"***\"");
            return truncate(json, PARAMS_MAX_LENGTH);
        } catch (Exception e) {
            return "[unserializable args: " + safeArgs.size() + "]";
        }
    }

    private boolean isIgnorable(Object arg) {
        return arg == null
                || arg instanceof HttpServletRequest
                || arg instanceof MultipartFile
                || arg.getClass().getName().startsWith("org.springframework")
                || arg.getClass().getName().startsWith("jakarta.servlet");
    }

    private String resolveIp(HttpServletRequest request) {
        String xff = request.getHeader("X-Forwarded-For");
        if (xff != null && !xff.isBlank()) {
            return xff.split(",")[0].trim();
        }
        String realIp = request.getHeader("X-Real-IP");
        if (realIp != null && !realIp.isBlank()) {
            return realIp.trim();
        }
        String remote = request.getRemoteAddr();
        return "0:0:0:0:0:0:0:1".equals(remote) ? "127.0.0.1" : remote;
    }

    private Long parseLong(String value) {
        try {
            return Long.parseLong(value);
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private String truncate(String value, int maxLength) {
        if (value == null) {
            return null;
        }
        return value.length() <= maxLength ? value : value.substring(0, maxLength);
    }
}
