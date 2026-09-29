package com.codedefect.server.audit;

import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;

/**
 * 操作审计注解：标注在 Controller 方法上，由 {@link OperationLogAspect} 环绕记录。
 *
 * <ul>
 *   <li>{@link #operation()} 操作类型（LOGIN/PREDICT/MODEL_TRAIN 等）；</li>
 *   <li>{@link #module()} 业务模块（AUTH/PROJECT/MODEL 等）；</li>
 *   <li>{@link #bizIdParam()} 作为业务 ID 的方法参数名（如 commitId / id），留空不记录；</li>
 *   <li>{@link #projectIdParam()} 作为项目 ID 的方法参数名，留空时尝试从返回值反射提取；</li>
 *   <li>{@link #recordParams()} 是否记录请求参数（密码等敏感场景可关闭）。</li>
 * </ul>
 */
@Target(ElementType.METHOD)
@Retention(RetentionPolicy.RUNTIME)
public @interface OperationLog {

    String operation();

    String module();

    String bizIdParam() default "";

    String projectIdParam() default "";

    boolean recordParams() default true;
}
