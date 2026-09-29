package com.codedefect.server.controller;

import com.codedefect.server.client.EngineClient;
import com.codedefect.server.client.EngineClient.EngineHealth;
import org.junit.jupiter.api.Test;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link SystemController} 轻量 Web 层测试：
 * 不启动 Spring 容器 / 不加载 Security，验证两种状态下的统一返回结构。
 */
class SystemControllerTest {

    private final EngineClient engineClient = mock(EngineClient.class);
    private final MockMvc mockMvc = MockMvcBuilders
            .standaloneSetup(new SystemController(engineClient))
            .build();

    @Test
    void shouldReturn200StructureWhenEngineUp() throws Exception {
        when(engineClient.checkHealth())
                .thenReturn(new EngineHealth("code-defect-engine", "UP", true));

        mockMvc.perform(get("/api/system/engine-health"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.message").value("success"))
                .andExpect(jsonPath("$.data.service").value("code-defect-engine"))
                .andExpect(jsonPath("$.data.status").value("UP"))
                // LLM 可选增强状态需原样透传（仅布尔，不含 Key）
                .andExpect(jsonPath("$.data.llmConfigured").value(true));
    }

    @Test
    void shouldReturn200StructureWhenBackendHealthy() throws Exception {
        mockMvc.perform(get("/api/system/health"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.message").value("success"))
                .andExpect(jsonPath("$.data.service").value("code-defect-server"))
                .andExpect(jsonPath("$.data.status").value("UP"));
    }

    @Test
    void shouldReturn503StructureWhenEngineDown() throws Exception {
        when(engineClient.checkHealth())
                .thenReturn(new EngineHealth("code-defect-engine", "DOWN", false));

        mockMvc.perform(get("/api/system/engine-health"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(503))
                .andExpect(jsonPath("$.message").value("AI engine unavailable"))
                .andExpect(jsonPath("$.data.service").value("code-defect-engine"))
                .andExpect(jsonPath("$.data.status").value("DOWN"));
    }
}
