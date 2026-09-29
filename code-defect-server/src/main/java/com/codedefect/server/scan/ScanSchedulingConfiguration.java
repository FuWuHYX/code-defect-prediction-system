package com.codedefect.server.scan;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;

/**
 * 定时扫描调度装配。
 *
 * <p>仅当 {@code app.scan.enabled=true}（缺省即 true）时本配置类才装配，
 * 同时通过 {@link EnableScheduling} 开启 Spring 定时能力；
 * 配置为 false 时整个类（含 {@link Scheduled} 方法）不进入容器，
 * 应用内不产生任何定时调用，手动触发接口仍可正常使用。</p>
 *
 * <p>Cron 来自 {@code app.scan.cron}，默认 {@code 0 0 2 * * ?}（每日 02:00）。</p>
 */
@Configuration
@EnableScheduling
@ConditionalOnProperty(prefix = "app.scan", name = "enabled", havingValue = "true", matchIfMissing = true)
public class ScanSchedulingConfiguration {

    private final ScanService scanService;

    public ScanSchedulingConfiguration(ScanService scanService) {
        this.scanService = scanService;
    }

    /**
     * 每日定时对全部已同步项目执行 同步→解析→预测 增量扫描。
     */
    @Scheduled(cron = "${app.scan.cron:0 0 2 * * ?}")
    public void scheduledAutoScan() {
        scanService.runScheduledScanAll();
    }
}
