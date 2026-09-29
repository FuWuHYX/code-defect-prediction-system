package com.codedefect.server.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.util.StringUtils;
import org.springframework.web.client.RestClient;

import java.time.Duration;

/**
 * RestClient 配置（Spring Boot 3 推荐的同步 HTTP 客户端）。
 *
 * 引擎地址来自 application.yml 的 engine.base-url，不在代码中写死；
 * 健康检查等轻量调用连接超时 3s、读取超时 5s，避免引擎不可用时长时间挂起；
 * Git Clone / Pull 可能耗时较久，单独提供读取超时 5 分钟的长连接客户端。
 *
 * 内部鉴权：所有 Engine 调用统一携带请求头 X-Engine-Token，
 * 取值来自环境变量 engine.internal-token（ENGINE_INTERNAL_TOKEN），
 * 未配置时视为未启用（不添加请求头）；该 token 仅 Spring Boot 持有，
 * 绝不返回给前端、绝不打印到日志。
 */
@Configuration
public class RestClientConfig {

    /** 内部鉴权请求头名（与 FastAPI 引擎约定一致） */
    private static final String ENGINE_TOKEN_HEADER = "X-Engine-Token";

    /** 建立 TCP 连接超时 */
    private static final Duration CONNECT_TIMEOUT = Duration.ofSeconds(3);

    /** 轻量调用等待响应读取超时 */
    private static final Duration READ_TIMEOUT = Duration.ofSeconds(5);

    /** Git Clone / Pull 等长耗时操作读取超时 */
    private static final Duration SYNC_READ_TIMEOUT = Duration.ofMinutes(5);

    /** CodeBERT 批量语义编码在 CPU 上可能耗时较长，给予 20 分钟读取超时 */
    private static final Duration SEMANTIC_READ_TIMEOUT = Duration.ofMinutes(20);

    @Bean
    public RestClient engineRestClient(@Value("${engine.base-url}") String engineBaseUrl,
                                       @Value("${engine.internal-token:}") String internalToken,
                                       EngineRequestIdInterceptor requestIdInterceptor) {
        return buildClient(engineBaseUrl, READ_TIMEOUT, internalToken, requestIdInterceptor);
    }

    /**
     * 供 Git 仓库同步等长耗时 Engine 接口使用的 RestClient。
     */
    @Bean
    public RestClient engineLongRunningRestClient(@Value("${engine.base-url}") String engineBaseUrl,
                                                  @Value("${engine.internal-token:}") String internalToken,
                                                  EngineRequestIdInterceptor requestIdInterceptor) {
        return buildClient(engineBaseUrl, SYNC_READ_TIMEOUT, internalToken, requestIdInterceptor);
    }

    /**
     * 供 CodeBERT 语义向量提取 / 语义模型训练等长耗时 Engine 接口使用的 RestClient。
     */
    @Bean
    public RestClient engineSemanticRestClient(@Value("${engine.base-url}") String engineBaseUrl,
                                               @Value("${engine.internal-token:}") String internalToken,
                                               EngineRequestIdInterceptor requestIdInterceptor) {
        return buildClient(engineBaseUrl, SEMANTIC_READ_TIMEOUT, internalToken, requestIdInterceptor);
    }

    private RestClient buildClient(String engineBaseUrl, Duration readTimeout,
                                   String internalToken,
                                   EngineRequestIdInterceptor requestIdInterceptor) {
        SimpleClientHttpRequestFactory requestFactory = new SimpleClientHttpRequestFactory();
        requestFactory.setConnectTimeout(CONNECT_TIMEOUT);
        requestFactory.setReadTimeout(readTimeout);

        RestClient.Builder builder = RestClient.builder()
                .baseUrl(engineBaseUrl)
                .requestFactory(requestFactory)
                // Server→Engine 全链路透传 X-Request-Id（在请求线程内动态读取）
                .requestInterceptor(requestIdInterceptor);
        if (StringUtils.hasText(internalToken)) {
            builder.defaultHeader(ENGINE_TOKEN_HEADER, internalToken);
        }
        return builder.build();
    }
}
