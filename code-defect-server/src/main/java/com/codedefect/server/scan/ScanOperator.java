package com.codedefect.server.scan;

/**
 * 扫描触发者上下文。
 *
 * <p>异步执行线程拿不到 SecurityContext / RequestContext，
 * 因此在 Controller 请求线程内构造并随任务传递，用于审计落库。</p>
 *
 * @param userId   触发用户ID；定时调度为 null（系统行为）
 * @param username 触发用户名；定时调度为 "system"
 * @param ip       触发请求 IP（手动触发）；定时调度为 null
 * @param userAgent 触发请求 UA（手动触发）；定时调度为 null
 * @param source   触发来源：MANUAL（手动）/ SCHEDULED（定时）
 */
public record ScanOperator(Long userId,
                           String username,
                           String ip,
                           String userAgent,
                           String source) {

    public static final String SOURCE_MANUAL = "MANUAL";
    public static final String SOURCE_SCHEDULED = "SCHEDULED";

    public static ScanOperator scheduled() {
        return new ScanOperator(null, "system", null, null, SOURCE_SCHEDULED);
    }

    public boolean isScheduled() {
        return SOURCE_SCHEDULED.equals(source);
    }
}
