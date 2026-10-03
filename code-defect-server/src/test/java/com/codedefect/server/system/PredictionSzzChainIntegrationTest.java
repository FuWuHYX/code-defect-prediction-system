package com.codedefect.server.system;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

import com.codedefect.server.service.PredictionService;
import com.codedefect.server.service.SzzLabelService;
import com.codedefect.server.vo.PredictionShapVO;
import com.codedefect.server.vo.PredictionVO;
import com.codedefect.server.vo.SzzApplyResultVO;
import com.codedefect.server.vo.SzzStartVO;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.when;

/**
 * 关键业务链路集成测试：登录鉴权 → 缺陷预测（发起/查询/SHAP）→ SZZ 标注（启动/候选/审核试算）。
 *
 * 与 {@link AuthSecurityIntegrationTest} 一致采用 RANDOM_PORT 真实 HTTP + 真实 Security
 * 过滤链；
 * 区别在于用 {@link MockitoBean} 替换 PredictionService / SzzLabelService 两个与 AI 引擎
 * 交互的应用服务边界——本测试锁死的是「Web 安全/路由/参数校验/数据权限/响应包装/审计」链路，
 * 不依赖引擎进程与真实模型，CI 环境可稳定运行。
 *
 * 测试项目/Commit/用户均使用高段固定 ID 物理插入并在用后物理删除，不污染开发库。
 */
@DisplayName("关键链路：登录 → 缺陷预测 → SZZ 标注")
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class PredictionSzzChainIntegrationTest {

        /* 高段固定 ID，避免与真实业务数据冲突 */
        private static final long ADMIN_UID = 990011L;
        private static final long USER_UID = 990012L;
        private static final long PROJECT_ID = 990010L;
        private static final long COMMIT_ID = 990020L;

        private static final String ADMIN_NAME = "__t_chain_admin__";
        private static final String ADMIN_PASS = "Chain@Admin1";
        private static final String USER_NAME = "__t_chain_user__";
        private static final String USER_PASS = "Chain@User12";

        @LocalServerPort
        private int port;

        @Autowired
        private TestRestTemplate restTemplate;

        @Autowired
        private JdbcTemplate jdbcTemplate;

        @Autowired
        private PasswordEncoder passwordEncoder;

        @MockitoBean
        private PredictionService predictionService;

        @MockitoBean
        private SzzLabelService szzLabelService;

        private String adminToken;

        private String userToken;

        @BeforeAll
        void seedData() {
                cleanup();
                jdbcTemplate.update(
                                "INSERT INTO sys_user(id, username, password_hash, nickname, role, status) "
                                                + "VALUES (?, ?, ?, ?, 'ADMIN', 1), (?, ?, ?, ?, 'USER', 1)",
                                ADMIN_UID, ADMIN_NAME, passwordEncoder.encode(ADMIN_PASS), "链路管理员",
                                USER_UID, USER_NAME, passwordEncoder.encode(USER_PASS), "链路普通用户");
                jdbcTemplate.update(
                                "INSERT INTO project(id, project_name, project_key, repository_url, "
                                                + "repository_provider, default_branch, created_by) "
                                                + "VALUES (?, ?, ?, 'https://github.com/example/chain.git', 'GIT', 'main', ?)",
                                PROJECT_ID, "链路测试项目", "__t_chain_project__", ADMIN_UID);
                jdbcTemplate.update(
                                "INSERT INTO commit_info(id, project_id, commit_hash, commit_message, commit_time) "
                                                + "VALUES (?, ?, ?, ?, NOW())",
                                COMMIT_ID, PROJECT_ID, "0123456789abcdef0123456789abcdef01234567",
                                "fix: chain test commit");
        }

        @AfterAll
        void cleanup() {
                // FK：先 commit 再 project，最后用户
                jdbcTemplate.update("DELETE FROM commit_info WHERE id = ?", COMMIT_ID);
                jdbcTemplate.update("DELETE FROM project WHERE id = ?", PROJECT_ID);
                jdbcTemplate.update("DELETE FROM sys_user WHERE id IN (?, ?)", ADMIN_UID, USER_UID);
        }

        @BeforeEach
        void stubEngineBoundary() {
                PredictionVO vo = new PredictionVO();
                vo.setId(990030L);
                vo.setCommitId(COMMIT_ID);
                vo.setModelId(1L);
                vo.setModelCode("FINAL_FUSION_LR");
                vo.setModelVersion("v6");
                vo.setPredictionLabel(1);
                vo.setDefectProbability(new BigDecimal("0.8200"));
                vo.setRiskLevel("HIGH");
                vo.setPredictionStatus("SUCCESS");
                vo.setShapStatus("SUCCESS");
                vo.setExplanationStatus("NOT_GENERATED");

                // 各用例使用的桩不同，统一 lenient 避免严格模式误报
                lenient().when(predictionService.predict(eq(COMMIT_ID), anyInt())).thenReturn(vo);
                lenient().when(predictionService.getLatest(eq(COMMIT_ID))).thenReturn(vo);

                PredictionShapVO shap = new PredictionShapVO();
                shap.setCommitId(COMMIT_ID);
                shap.setPredictionId(990030L);
                shap.setModelCode("FINAL_FUSION_LR");
                shap.setExplainerType("LinearExplainer");
                shap.setTopN(1);
                shap.setContributions(List.of());
                lenient().when(predictionService.getShap(eq(COMMIT_ID), anyInt())).thenReturn(shap);

                lenient().when(szzLabelService.startRun(any()))
                                .thenReturn(new SzzStartVO(PROJECT_ID, "chain-task-001"));
                lenient().when(szzLabelService.listCandidates(
                                eq(PROJECT_ID), any(), any(), any(), anyInt(), anyInt(), anyInt()))
                                .thenReturn(Map.of(
                                                "records", List.of(),
                                                "total", 0,
                                                "page", 1,
                                                "pageSize", 20));
                lenient().when(szzLabelService.apply(any())).thenReturn(new SzzApplyResultVO(
                                PROJECT_ID, "review", 1, 0, 1, null,
                                List.of(), List.of(), Map.of("total", 0)));
        }

        /* ---------------- 链路一：登录 → 预测 → SHAP ---------------- */

        @Test
        @DisplayName("ADMIN 登录后完成预测发起/结果查询/SHAP 查询")
        void loginThenPredictChain() {
                adminToken = login(ADMIN_NAME, ADMIN_PASS);

                // ① 发起预测：真实 Security + JWT + 数据权限（ADMIN 全量）
                ResponseEntity<Map> predict = post("/api/predictions/" + COMMIT_ID + "?topN=10",
                                adminToken, null);
                assertEquals(200, predict.getStatusCode().value());
                assertEquals(200, predict.getBody().get("code"));
                Map predictData = (Map) predict.getBody().get("data");
                assertEquals("HIGH", predictData.get("riskLevel"));
                assertEquals("SUCCESS", predictData.get("predictionStatus"));

                // ② 查询最近一次预测结果
                ResponseEntity<Map> latest = get("/api/predictions/" + COMMIT_ID, adminToken);
                assertEquals(200, latest.getStatusCode().value());
                assertEquals("FINAL_FUSION_LR", ((Map) latest.getBody().get("data")).get("modelCode"));

                // ③ 查询 SHAP 解释
                ResponseEntity<Map> shap = get("/api/predictions/" + COMMIT_ID + "/shap?topN=10",
                                adminToken);
                assertEquals(200, shap.getStatusCode().value());
                Map shapData = (Map) shap.getBody().get("data");
                assertEquals("LinearExplainer", shapData.get("explainerType"));
                assertEquals(COMMIT_ID, ((Number) shapData.get("commitId")).longValue());
        }

        /* ---------------- 链路二：SZZ 启动 → 候选 → 试算 ---------------- */

        @Test
        @DisplayName("ADMIN 完成 SZZ 启动/候选查询/审核试算")
        void szzReviewChain() {
                String token = login(ADMIN_NAME, ADMIN_PASS);

                // ① 启动 SZZ 后台分析
                ResponseEntity<Map> start = post("/api/szz/tasks", token, Map.of(
                                "projectId", PROJECT_ID,
                                "since", "2024-01-01",
                                "until", "2024-06-30"));
                assertEquals(200, start.getStatusCode().value(), "SZZ 启动被拒：" + start.getBody());
                Map startData = (Map) start.getBody().get("data");
                assertEquals("chain-task-001", startData.get("taskId"));

                // ② 查询候选（分页 + 证据条数）
                ResponseEntity<Map> candidates = get(
                                "/api/szz/candidates?projectId=" + PROJECT_ID + "&page=1&pageSize=20&evidenceLimit=20",
                                token);
                assertEquals(200, candidates.getStatusCode().value());
                Map candidatePage = (Map) candidates.getBody().get("data");
                assertEquals(0, ((Number) candidatePage.get("total")).intValue());

                // ③ 审核试算（review 不写库）
                Map<String, Object> reviewBody = Map.of(
                                "projectId", PROJECT_ID,
                                "mode", "review",
                                "decisions", List.of(Map.of(
                                                "commitId", COMMIT_ID,
                                                "decision", "ACCEPT",
                                                "note", "链路测试备注")));
                ResponseEntity<Map> review = post("/api/szz/apply", token, reviewBody);
                assertEquals(200, review.getStatusCode().value());
                Map reviewData = (Map) review.getBody().get("data");
                assertEquals("review", reviewData.get("mode"));
                assertEquals(1, ((Number) reviewData.get("wouldWrite")).intValue());
        }

        @Test
        @DisplayName("SZZ 审核决策超过 500 条 → 400 参数校验失败")
        void applyRejectsMoreThan500Decisions() {
                String token = login(ADMIN_NAME, ADMIN_PASS);
                List<Map<String, Object>> decisions = new ArrayList<>();
                for (int i = 0; i < 501; i++) {
                        decisions.add(Map.of("commitId", COMMIT_ID, "decision", "ACCEPT"));
                }
                ResponseEntity<Map> resp = post("/api/szz/apply", token, Map.of(
                                "projectId", PROJECT_ID,
                                "mode", "review",
                                "decisions", decisions));
                assertEquals(400, resp.getStatusCode().value());
                assertEquals(400, resp.getBody().get("code"));
        }

        /* ---------------- 链路三：普通用户的数据/功能边界 ---------------- */

        @Test
        @DisplayName("USER 不能预测他人项目 Commit（HTTP 403 对齐 body.code），SZZ 接口在 Security 层直接 403")
        void userBlockedOnBothChains() {
                userToken = login(USER_NAME, USER_PASS);
                assertNotNull(userToken);

                // 项目归属 ADMIN：DataScope 业务层拒绝，HTTP 状态码对齐 body.code=403
                ResponseEntity<Map> predict = post("/api/predictions/" + COMMIT_ID, userToken, null);
                assertEquals(403, predict.getStatusCode().value());
                assertEquals(403, predict.getBody().get("code"));

                // /api/szz/** 仅 ADMIN：Security 过滤链真 403
                ResponseEntity<Map> candidates = get(
                                "/api/szz/candidates?projectId=" + PROJECT_ID, userToken);
                assertEquals(403, candidates.getStatusCode().value());
                assertEquals(403, candidates.getBody().get("code"));

                ResponseEntity<Map> apply = post("/api/szz/apply", userToken, Map.of(
                                "projectId", PROJECT_ID,
                                "mode", "review",
                                "decisions", List.of()));
                assertEquals(403, apply.getStatusCode().value());
        }

        /* ---------------- helpers ---------------- */

        private String login(String username, String password) {
                ResponseEntity<Map> resp = restTemplate.postForEntity(
                                "http://localhost:" + port + "/api/auth/login",
                                new HttpEntity<>(Map.of("username", username, "password", password)),
                                Map.class);
                assertEquals(200, resp.getBody().get("code"), "登录失败：" + resp.getBody());
                return (String) ((Map) resp.getBody().get("data")).get("token");
        }

        private ResponseEntity<Map> get(String path, String token) {
                HttpHeaders headers = new HttpHeaders();
                if (token != null) {
                        headers.setBearerAuth(token);
                }
                return restTemplate.exchange(
                                "http://localhost:" + port + path, HttpMethod.GET,
                                new HttpEntity<>(headers), Map.class);
        }

        private ResponseEntity<Map> post(String path, String token, Map<String, Object> body) {
                HttpHeaders headers = new HttpHeaders();
                headers.setContentType(MediaType.APPLICATION_JSON);
                if (token != null) {
                        headers.setBearerAuth(token);
                }
                HttpEntity<?> payload = body == null
                                ? new HttpEntity<>(headers)
                                : new HttpEntity<>(body, headers);
                return restTemplate.exchange(
                                "http://localhost:" + port + path, HttpMethod.POST, payload, Map.class);
        }
}
