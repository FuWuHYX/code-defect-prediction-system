package com.codedefect.server.scan;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

import java.util.concurrent.ThreadPoolExecutor;

/**
 * 扫描任务异步执行器配置。
 *
 * <p>手动触发（单项目 / 全量）统一提交到该线程池异步执行，HTTP 请求立即返回；
 * 无论 app.scan.enabled 是否关闭，手动扫描都可用，故本配置不设条件装配。</p>
 *
 * <p>拒绝策略 CALLER_RUNS：线程池与队列满时退化为调用线程同步执行，
 * 保证扫描任务不丢失（接口响应会变慢，但不会静默丢任务）。</p>
 */
@Configuration
public class ScanExecutorConfig {

    @Bean(name = "scanTaskExecutor")
    public ThreadPoolTaskExecutor scanTaskExecutor() {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(2);
        executor.setMaxPoolSize(4);
        executor.setQueueCapacity(100);
        executor.setThreadNamePrefix("auto-scan-");
        executor.setRejectedExecutionHandler(new ThreadPoolExecutor.CallerRunsPolicy());
        // 应用关闭时等待在途扫描任务落终态，避免任务悬挂在 RUNNING
        executor.setWaitForTasksToCompleteOnShutdown(true);
        executor.setAwaitTerminationSeconds(30);
        executor.initialize();
        return executor;
    }
}
