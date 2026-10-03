package com.codedefect.server.system;

import java.util.Map;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.MethodOrderer;
import org.junit.jupiter.api.Order;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.junit.jupiter.api.TestMethodOrder;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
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

import com.codedefect.server.security.JwtUtil;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

/**
 * JWT 认证 + 角色鉴权全链集成测试（RANDOM_PORT 真实 HTTP + 真实 Security 过滤链）：
 * 8. 无 Token 401；Token 非法 / 过期 401；白名单放行；
 * 9. USER 访问用户管理 403、个人中心 200；10. ADMIN 可访问用户管理；
 * 登录成功 / 密码错误 / 用户不存在；7. /auth/me。
 *
 * 测试用户通过 JdbcTemplate 物理插入（BCrypt），测试结束后物理删除，不污染开发库。
 */
@DisplayName("JWT 认证与角色鉴权")
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class AuthSecurityIntegrationTest {

    static final String ADMIN_NAME = "__t_admin__";
    static final String ADMIN_PASS = "Admin@123";
    static final String USER_NAME = "__t_user__";
    static final String USER_PASS = "User@12345";

    /** 数据权限测试专用项目标识（测试结束后物理删除，避免唯一索引占用影响重跑） */
    static final String ADMIN_PROJECT_KEY = "__t_scope_admin__";
    static final String USER_PROJECT_KEY = "__t_scope_user__";

    @LocalServerPort
    private int port;

    @Autowired
    private TestRestTemplate restTemplate;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private PasswordEncoder passwordEncoder;

    @Value("${jwt.secret}")
    private String jwtSecret;

    private String adminToken;

    private String userToken;

    @BeforeAll
    void setupUsers() {
        cleanupUsers();
        jdbcTemplate.update(
                "INSERT INTO sys_user(username, password_hash, nickname, email, role, status) "
                        + "VALUES (?, ?, ?, ?, ?, 1)",
                ADMIN_NAME, passwordEncoder.encode(ADMIN_PASS), "测试管理员",
                ADMIN_NAME + "@test.com", "ADMIN");
        jdbcTemplate.update(
                "INSERT INTO sys_user(username, password_hash, nickname, email, role, status) "
                        + "VALUES (?, ?, ?, ?, ?, 1)",
                USER_NAME, passwordEncoder.encode(USER_PASS), "测试用户",
                USER_NAME + "@test.com", "USER");
    }

    @AfterAll
    void cleanupUsers() {
        // 先物理清理本测试产生的项目（project_key 全局唯一，不清会导致重跑冲突）
        jdbcTemplate.update(
                "DELETE FROM project WHERE project_key IN (?, ?)",
                ADMIN_PROJECT_KEY, USER_PROJECT_KEY);
        jdbcTemplate.update("DELETE FROM sys_user WHERE username IN (?, ?)", ADMIN_NAME, USER_NAME);
    }

    /* ---------------- 白名单与 Token 异常 ---------------- */

    @Test
    @Order(1)
    @DisplayName("健康检查白名单无需 Token")
    void whitelistHealthPermitted() {
        ResponseEntity<Map> resp = get("/api/system/health", null);
        assertEquals(200, resp.getStatusCode().value());
        assertEquals(200, resp.getBody().get("code"));
    }

    @Test
    @Order(2)
    @DisplayName("8. 无 Token 访问受保护接口 → 401 Result JSON")
    void noTokenReturns401() {
        ResponseEntity<Map> resp = get("/api/users", null);
        assertEquals(401, resp.getStatusCode().value());
        assertEquals(401, resp.getBody().get("code"));
    }

    @Test
    @Order(3)
    @DisplayName("Token 非法 → 401")
    void invalidTokenReturns401() {
        ResponseEntity<Map> resp = get("/api/users", "not-a-real-jwt");
        assertEquals(401, resp.getStatusCode().value());
    }

    @Test
    @Order(4)
    @DisplayName("Token 过期 → 401")
    void expiredTokenReturns401() {
        // expiration 为负数 → 签发即过期的合法结构 Token
        JwtUtil expiredJwtUtil = new JwtUtil(jwtSecret, -1_000L);
        String expired = expiredJwtUtil.generateToken(1L, "expired-user", "USER");
        ResponseEntity<Map> resp = get("/api/users", expired);
        assertEquals(401, resp.getStatusCode().value());
    }

    /* ---------------- 登录 ---------------- */

    @Test
    @Order(5)
    @DisplayName("登录失败：密码错误 / 用户不存在 → 401“用户名或密码错误”")
    void loginFailures() {
        ResponseEntity<Map> wrong = postLogin(ADMIN_NAME, "wrong-password");
        assertEquals(401, wrong.getStatusCode().value());
        assertEquals(401, wrong.getBody().get("code"));

        ResponseEntity<Map> unknown = postLogin("__no_such_user__", "whatever");
        assertEquals(401, unknown.getStatusCode().value());
        assertEquals(401, unknown.getBody().get("code"));
    }

    @Test
    @Order(6)
    @DisplayName("10. ADMIN 登录成功并可访问用户管理")
    void adminCanAccessUserManagement() {
        ResponseEntity<Map> loginResp = postLogin(ADMIN_NAME, ADMIN_PASS);
        assertEquals(200, loginResp.getBody().get("code"));
        Map data = (Map) loginResp.getBody().get("data");
        adminToken = (String) data.get("token");
        assertNotNull(adminToken);
        assertEquals("ADMIN", data.get("role"));

        ResponseEntity<Map> resp = get("/api/users?page=1&size=10", adminToken);
        assertEquals(200, resp.getStatusCode().value());
        assertEquals(200, resp.getBody().get("code"));
        assertNotNull(((Map) resp.getBody().get("data")).get("records"));
    }

    @Test
    @Order(7)
    @DisplayName("9. USER 访问用户管理 → 403；访问个人中心 → 200")
    void userRoleRules() {
        ResponseEntity<Map> loginResp = postLogin(USER_NAME, USER_PASS);
        Map data = (Map) loginResp.getBody().get("data");
        userToken = (String) data.get("token");
        assertNotNull(userToken);

        ResponseEntity<Map> users = get("/api/users", userToken);
        assertEquals(403, users.getStatusCode().value());
        assertEquals(403, users.getBody().get("code"));

        ResponseEntity<Map> profile = get("/api/users/profile", userToken);
        assertEquals(200, profile.getStatusCode().value());
        assertEquals(USER_NAME, ((Map) profile.getBody().get("data")).get("username"));
    }

    @Test
    @Order(8)
    @DisplayName("7. /api/auth/me 返回当前登录用户（ADMIN）")
    void meReturnsCurrentUser() {
        ResponseEntity<Map> resp = get("/api/auth/me", adminToken);
        assertEquals(200, resp.getStatusCode().value());
        Map data = (Map) resp.getBody().get("data");
        assertEquals(ADMIN_NAME, data.get("username"));
        assertEquals("ADMIN", data.get("role"));
        assertEquals(ADMIN_NAME + "@test.com", data.get("email"));
    }

    /* ---------------- 禁用 / 删除用户的旧 Token ---------------- */

    @Test
    @Order(9)
    @DisplayName("11. 被禁用用户的旧 Token → 401（实时查库校验）")
    void disabledUserOldTokenRejected() {
        String token = loginToken(USER_NAME, USER_PASS);
        assertEquals(200, get("/api/users/profile", token).getStatusCode().value());

        jdbcTemplate.update("UPDATE sys_user SET status = 0 WHERE username = ?", USER_NAME);
        try {
            ResponseEntity<Map> resp = get("/api/users/profile", token);
            assertEquals(401, resp.getStatusCode().value());
            assertEquals(401, resp.getBody().get("code"));
        } finally {
            jdbcTemplate.update("UPDATE sys_user SET status = 1 WHERE username = ?", USER_NAME);
        }

        // 重新启用后同一 Token 恢复可用 → 证明 401 来自实时状态校验而非 Token 失效
        assertEquals(200, get("/api/users/profile", token).getStatusCode().value());
    }

    @Test
    @Order(10)
    @DisplayName("12. 被逻辑删除用户的旧 Token → 401")
    void deletedUserOldTokenRejected() {
        String token = loginToken(USER_NAME, USER_PASS);

        jdbcTemplate.update("UPDATE sys_user SET is_deleted = 1 WHERE username = ?", USER_NAME);
        try {
            ResponseEntity<Map> resp = get("/api/users/profile", token);
            assertEquals(401, resp.getStatusCode().value());
            assertEquals(401, resp.getBody().get("code"));
        } finally {
            jdbcTemplate.update("UPDATE sys_user SET is_deleted = 0 WHERE username = ?", USER_NAME);
        }
    }

    @Test
    @Order(11)
    @DisplayName("13. 数据权限：USER 可自建并管理自己的项目，但不能操作他人项目；全量扫描仍仅 ADMIN")
    void userProjectDataScope() {
        // ADMIN 先建一个归属 ADMIN 的项目（created_by=管理员）
        ResponseEntity<Map> adminCreated = post("/api/projects", adminToken, projectBody(ADMIN_PROJECT_KEY));
        assertEquals(200, adminCreated.getBody().get("code"), "ADMIN 建项目失败：" + adminCreated.getBody());
        Long adminProjectId = ((Number) adminCreated.getBody().get("data")).longValue();

        String token = loginToken(USER_NAME, USER_PASS);

        // ① USER 可以新建自己的项目（登录即可，归属自己）
        ResponseEntity<Map> userCreated = post("/api/projects", token, projectBody(USER_PROJECT_KEY));
        assertEquals(200, userCreated.getBody().get("code"), "USER 自建项目失败：" + userCreated.getBody());
        Long userProjectId = ((Number) userCreated.getBody().get("data")).longValue();

        // ② USER 查看自己的项目 → 200
        assertEquals(200, get("/api/projects/" + userProjectId, token).getBody().get("code"));

        // ③ USER 项目列表只能看到自己的项目（数据归属隔离，不含 ADMIN 项目）
        ResponseEntity<Map> list = get("/api/projects?page=1&size=100", token);
        Map page = (Map) list.getBody().get("data");
        java.util.List<Map> records = (java.util.List<Map>) page.get("records");
        assertEquals(1L, ((Number) page.get("total")).longValue(), "USER 列表应只有自己的 1 个项目");
        assertEquals(USER_PROJECT_KEY, records.get(0).get("projectKey"));

        // ④ USER 对 ADMIN 的项目：读 / 改 / 删均被归属校验拒绝（业务异常 body code=403）
        assertEquals(403, get("/api/projects/" + adminProjectId, token).getBody().get("code"));
        assertEquals(403, put("/api/projects/" + adminProjectId, token,
                projectBody(ADMIN_PROJECT_KEY)).getBody().get("code"));
        assertEquals(403, delete("/api/projects/" + adminProjectId, token).getBody().get("code"));

        // ⑤ ADMIN 仍可访问 USER 的项目（全量数据范围）
        assertEquals(200, get("/api/projects/" + userProjectId, adminToken).getBody().get("code"));

        // ⑥ 跨所有项目的全量扫描仍仅 ADMIN：USER 在 Security 过滤链直接 403
        ResponseEntity<Map> scanAll = post("/api/scan/run", token, Map.of());
        assertEquals(403, scanAll.getStatusCode().value());

        // ⑦ 操作日志登录即可访问，且 USER 只能看到自己的日志
        ResponseEntity<Map> logs = get("/api/operation-logs?page=1&size=100", token);
        assertEquals(200, logs.getBody().get("code"));
        Map logPage = (Map) logs.getBody().get("data");
        java.util.List<Map> logRecords = (java.util.List<Map>) logPage.get("records");
        assertNotNull(logRecords);
        for (Map row : logRecords) {
            assertEquals(USER_NAME, row.get("username"), "普通用户日志中出现了他人记录");
        }
    }

    @Test
    @Order(12)
    @DisplayName("14. SZZ 标注全流程对 USER 一律 403（Security 层锁死 /api/szz/**）")
    void userCannotAccessSzzEndpoints() {
        String token = loginToken(USER_NAME, USER_PASS);

        ResponseEntity<Map> start = post("/api/szz/tasks", token,
                Map.of("projectId", 1, "since", "2024-01-01", "until", "2024-06-30"));
        assertEquals(403, start.getStatusCode().value());
        assertEquals(403, start.getBody().get("code"));

        ResponseEntity<Map> active = get("/api/szz/tasks/active?projectId=1", token);
        assertEquals(403, active.getStatusCode().value());

        ResponseEntity<Map> runs = get("/api/szz/runs?projectId=1", token);
        assertEquals(403, runs.getStatusCode().value());

        ResponseEntity<Map> candidates = get(
                "/api/szz/candidates?projectId=1&page=1&pageSize=20", token);
        assertEquals(403, candidates.getStatusCode().value());

        ResponseEntity<Map> stats = get("/api/szz/labels/stats", token);
        assertEquals(403, stats.getStatusCode().value());

        ResponseEntity<Map> apply = post("/api/szz/apply", token,
                Map.of("projectId", 1, "mode", "review", "decisions", java.util.List.of()));
        assertEquals(403, apply.getStatusCode().value());
    }

    /* ---------------- helpers ---------------- */

    private Map<String, Object> projectBody(String projectKey) {
        return Map.of(
                "projectName", projectKey + " 项目",
                "projectKey", projectKey,
                "repositoryUrl", "https://github.com/example/" + projectKey + ".git",
                "repositoryProvider", "GIT",
                "defaultBranch", "main");
    }

    private String loginToken(String username, String password) {
        ResponseEntity<Map> resp = postLogin(username, password);
        Map data = (Map) resp.getBody().get("data");
        assertNotNull(data, "登录失败：" + resp.getBody());
        String token = (String) data.get("token");
        assertNotNull(token);
        return token;
    }

    private ResponseEntity<Map> get(String path, String token) {
        HttpHeaders headers = new HttpHeaders();
        if (token != null) {
            headers.setBearerAuth(token);
        }
        return restTemplate.exchange(
                "http://localhost:" + port + path, HttpMethod.GET, new HttpEntity<>(headers), Map.class);
    }

    private ResponseEntity<Map> post(String path, String token, Map<String, Object> body) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        if (token != null) {
            headers.setBearerAuth(token);
        }
        return restTemplate.exchange(
                "http://localhost:" + port + path, HttpMethod.POST,
                new HttpEntity<>(body, headers), Map.class);
    }

    private ResponseEntity<Map> put(String path, String token, Map<String, Object> body) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        if (token != null) {
            headers.setBearerAuth(token);
        }
        return restTemplate.exchange(
                "http://localhost:" + port + path, HttpMethod.PUT,
                new HttpEntity<>(body, headers), Map.class);
    }

    private ResponseEntity<Map> delete(String path, String token) {
        HttpHeaders headers = new HttpHeaders();
        if (token != null) {
            headers.setBearerAuth(token);
        }
        return restTemplate.exchange(
                "http://localhost:" + port + path, HttpMethod.DELETE,
                new HttpEntity<>(headers), Map.class);
    }

    private ResponseEntity<Map> postLogin(String username, String password) {
        return restTemplate.postForEntity(
                "http://localhost:" + port + "/api/auth/login",
                new HttpEntity<>(Map.of("username", username, "password", password)),
                Map.class);
    }
}
