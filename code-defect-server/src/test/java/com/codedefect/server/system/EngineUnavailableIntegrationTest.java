package com.codedefect.server.system;

import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import java.net.ServerSocket;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

/**
 * FastAPI 未启动场景的整链集成测试：
 * 把 engine.base-url 指向一个无服务监听的端口，
 * 通过真实 HTTP 请求 Spring Boot 的 /api/system/engine-health，
 * 验证接口不抛未处理异常，并返回 503 / DOWN 降级结构。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class EngineUnavailableIntegrationTest {

    /** 无服务监听的空闲端口，模拟引擎宕机 */
    static final int DEAD_PORT;

    static {
        try (ServerSocket socket = new ServerSocket(0)) {
            DEAD_PORT = socket.getLocalPort();
        } catch (Exception e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    @DynamicPropertySource
    static void overrideEngineBaseUrl(DynamicPropertyRegistry registry) {
        registry.add("engine.base-url", () -> "http://localhost:" + DEAD_PORT);
    }

    @LocalServerPort
    private int port;

    @Test
    @SuppressWarnings("unchecked")
    void shouldReturnDownWhenFastApiNotStarted() {
        TestRestTemplate restTemplate = new TestRestTemplate();
        String url = "http://localhost:" + port + "/api/system/engine-health";

        Map<String, Object> body = assertDoesNotThrow(
                () -> restTemplate.getForObject(url, Map.class));

        assertNotNull(body);
        assertEquals(503, body.get("code"));
        assertEquals("AI engine unavailable", body.get("message"));

        Map<String, Object> data = (Map<String, Object>) body.get("data");
        assertEquals("code-defect-engine", data.get("service"));
        assertEquals("DOWN", data.get("status"));
    }
}
