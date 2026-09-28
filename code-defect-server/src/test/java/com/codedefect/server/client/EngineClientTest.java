package com.codedefect.server.client;

import com.codedefect.server.client.EngineClient.EngineHealth;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

import java.net.ServerSocket;
import java.time.Duration;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withServerError;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

/**
 * {@link EngineClient} 单元测试：
 * 正常 UP、非 2xx 降级、响应体损坏降级、FastAPI 未启动（连接被拒）降级。
 */
class EngineClientTest {

    private static final String STUB_BASE_URL = "http://engine-stub";
    private static final String HEALTH_JSON = """
            {
              "code": 200,
              "message": "success",
              "data": {"service": "code-defect-engine", "status": "UP"}
            }
            """;

    @Test
    void shouldReturnUpWhenFastApiHealthy() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EngineClient client = new EngineClient(builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/health"))
                .andExpect(method(HttpMethod.GET))
                .andRespond(withSuccess(HEALTH_JSON, MediaType.APPLICATION_JSON));

        EngineHealth health = assertDoesNotThrow(client::checkHealth);

        assertTrue(health.isUp());
        assertEquals("code-defect-engine", health.service());
        assertEquals("UP", health.status());
        server.verify();
    }

    @Test
    void shouldReturnDownWhenNon2xx() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EngineClient client = new EngineClient(builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/health"))
                .andRespond(withServerError());

        EngineHealth health = assertDoesNotThrow(client::checkHealth);

        assertFalse(health.isUp());
        assertEquals("DOWN", health.status());
        assertEquals("code-defect-engine", health.service());
        server.verify();
    }

    @Test
    void shouldReturnDownWhenBodyBroken() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EngineClient client = new EngineClient(builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/health"))
                .andRespond(withSuccess("this-is-not-json", MediaType.APPLICATION_JSON));

        EngineHealth health = assertDoesNotThrow(client::checkHealth);

        assertFalse(health.isUp());
        assertEquals("DOWN", health.status());
    }

    @Test
    void shouldReturnDownWhenFastApiNotStarted() throws Exception {
        // 取一个当前空闲端口并立即释放，模拟 FastAPI 未启动（连接被拒）
        int deadPort;
        try (ServerSocket socket = new ServerSocket(0)) {
            deadPort = socket.getLocalPort();
        }

        SimpleClientHttpRequestFactory requestFactory = new SimpleClientHttpRequestFactory();
        requestFactory.setConnectTimeout(Duration.ofSeconds(2));
        requestFactory.setReadTimeout(Duration.ofSeconds(2));
        RestClient restClient = RestClient.builder()
                .baseUrl("http://localhost:" + deadPort)
                .requestFactory(requestFactory)
                .build();
        EngineClient client = new EngineClient(restClient);

        EngineHealth health = assertDoesNotThrow(client::checkHealth);

        assertFalse(health.isUp());
        assertEquals("DOWN", health.status());
        assertEquals("code-defect-engine", health.service());
    }
}
