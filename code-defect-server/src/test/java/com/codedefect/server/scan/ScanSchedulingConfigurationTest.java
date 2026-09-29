package com.codedefect.server.scan;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;

/**
 * {@link ScanSchedulingConfiguration} 条件装配验证（TR-4.4）：
 * - 缺省（不配置 app.scan.enabled）：调度器装配；
 * - app.scan.enabled=true：装配；
 * - app.scan.enabled=false：不装配，应用内不存在定时调用入口。
 *
 * <p>使用轻量 ApplicationContextRunner，不启动完整 Spring 容器。</p>
 */
class ScanSchedulingConfigurationTest {

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withBean(ScanService.class, () -> mock(ScanService.class))
            .withUserConfiguration(ScanSchedulingConfiguration.class);

    @Test
    @DisplayName("缺省配置（matchIfMissing）：定时调度器装配")
    void schedulerAssembledByDefault() {
        contextRunner.run(context ->
                assertThat(context).hasSingleBean(ScanSchedulingConfiguration.class));
    }

    @Test
    @DisplayName("app.scan.enabled=true：定时调度器装配")
    void schedulerAssembledWhenEnabled() {
        contextRunner
                .withPropertyValues("app.scan.enabled=true")
                .run(context ->
                        assertThat(context).hasSingleBean(ScanSchedulingConfiguration.class));
    }

    @Test
    @DisplayName("TR-4.4 app.scan.enabled=false：定时调度器不装配（@ConditionalOnProperty 生效）")
    void schedulerAbsentWhenDisabled() {
        contextRunner
                .withPropertyValues("app.scan.enabled=false")
                .run(context ->
                        assertThat(context).doesNotHaveBean(ScanSchedulingConfiguration.class));
    }
}
