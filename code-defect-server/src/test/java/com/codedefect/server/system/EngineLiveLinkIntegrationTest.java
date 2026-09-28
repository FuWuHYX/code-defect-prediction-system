package com.codedefect.server.system;

import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.boot.test.web.client.TestRestTemplate;

import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;

/**
 * Java → FastAPI 实时联调测试。
 *
 * 仅当本地 code-defect-engine（localhost:8000）已启动时执行，否则自动跳过，
 * 保证普通 mvn test 在 Python 服务未启动时不会失败。
 *
 * 手动验证步骤：
 * 1. 先启动 code-defect-engine（:8000）
 * 2. 执行 mvn test -Dtest=EngineLiveLinkIntegrationTest
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class EngineLiveLinkIntegrationTest {

    private static final String ENGINE_HOST = "localhost";
    private static final int ENGINE_PORT = 8000;

    @LocalServerPort
    private int port;

    @Test
    @SuppressWarnings("unchecked")
    void shouldGetUpThroughSpringBootWhenFastApiRunning() {
        Assumptions.assumeTrue(isEngineReachable(),
                "FastAPI 引擎未启动（localhost:8000），跳过实时联调测试");

        TestRestTemplate restTemplate = new TestRestTemplate();
        Map<String, Object> body = restTemplate.getForObject(
                "http://localhost:" + port + "/api/system/engine-health", Map.class);

        assertEquals(200, body.get("code"));
        assertEquals("success", body.get("message"));

        Map<String, Object> data = (Map<String, Object>) body.get("data");
        assertEquals("code-defect-engine", data.get("service"));
        assertEquals("UP", data.get("status"));
    }

    private boolean isEngineReachable() {
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(ENGINE_HOST, ENGINE_PORT), 500);
            return true;
        } catch (Exception e) {
            return false;
        }
    }
}
