package com.codedefect.server.service;

import com.codedefect.server.entity.SysUser;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.SysUserMapper;
import com.codedefect.server.security.JwtUtil;
import com.codedefect.server.service.impl.AuthServiceImpl;
import com.codedefect.server.vo.CurrentUserVO;
import com.codedefect.server.vo.LoginRequest;
import com.codedefect.server.vo.LoginResponse;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;

import java.util.Objects;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link AuthServiceImpl} 登录认证测试：
 * 登录成功 / 密码错误 / 用户不存在 / 禁用用户 / 旧格式密码兼容升级 / 当前用户查询。
 */
class AuthServiceImplTest {

    private SysUserMapper sysUserMapper;
    private AuthServiceImpl service;
    private PasswordEncoder encoder;

    @BeforeEach
    void setUp() {
        sysUserMapper = mock(SysUserMapper.class);
        encoder = new BCryptPasswordEncoder();
        JwtUtil jwtUtil = new JwtUtil(
                "code-defect-prediction-system-jwt-secret-key-2026-please-change-in-production",
                60_000L);
        service = new AuthServiceImpl(sysUserMapper, encoder, jwtUtil);
    }

    private SysUser user(String hash, int status) {
        SysUser u = new SysUser();
        u.setId(1L);
        u.setUsername("admin");
        u.setPasswordHash(hash);
        u.setNickname("管理员");
        u.setRole("ADMIN");
        u.setStatus(status);
        return u;
    }

    private LoginRequest loginRequest(String username, String password) {
        LoginRequest req = new LoginRequest();
        req.setUsername(username);
        req.setPassword(password);
        return req;
    }

    @Test
    @DisplayName("1. 登录成功：返回 token/用户信息，并刷新最后登录时间")
    void loginSuccess() {
        when(sysUserMapper.selectOne(any())).thenReturn(
                user(encoder.encode("Admin@123"), 1));

        LoginResponse resp = service.login(loginRequest("admin", "Admin@123"), null);

        assertNotNull(resp.getToken());
        assertEquals(1L, resp.getUserId());
        assertEquals("admin", resp.getUsername());
        assertEquals("ADMIN", resp.getRole());
        assertEquals("管理员", resp.getNickname());
        // 刷新最后登录时间
        ArgumentCaptor<SysUser> captor = ArgumentCaptor.forClass(SysUser.class);
        verify(sysUserMapper).updateById(captor.capture());
        assertNotNull(captor.getValue().getLastLoginTime());
    }

    @Test
    @DisplayName("2. 密码错误：统一返回“用户名或密码错误”")
    void loginWrongPassword() {
        when(sysUserMapper.selectOne(any())).thenReturn(
                user(encoder.encode("Admin@123"), 1));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.login(loginRequest("admin", "wrong-pass"), null));
        assertEquals(401, ex.getCode());
        assertEquals("用户名或密码错误", ex.getMessage());
    }

    @Test
    @DisplayName("3. 用户不存在：同样返回“用户名或密码错误”（防账号枚举）")
    void loginUnknownUser() {
        when(sysUserMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.login(loginRequest("ghost", "any-pass"), null));
        assertEquals(401, ex.getCode());
        assertEquals("用户名或密码错误", ex.getMessage());
    }

    @Test
    @DisplayName("4. 禁用用户不能登录")
    void loginDisabledUser() {
        when(sysUserMapper.selectOne(any())).thenReturn(
                user(encoder.encode("Admin@123"), 0));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.login(loginRequest("admin", "Admin@123"), null));
        assertEquals(403, ex.getCode());
        assertEquals("账号已被禁用，请联系管理员", ex.getMessage());
    }

    @Test
    @DisplayName("旧格式密码（非 BCrypt）兼容登录，并升级为 BCrypt 存储")
    void loginLegacyPasswordUpgradedToBcrypt() {
        when(sysUserMapper.selectOne(any())).thenReturn(user("legacy-plain-pass", 1));

        LoginResponse resp = service.login(loginRequest("admin", "legacy-plain-pass"), null);
        assertNotNull(resp.getToken());

        ArgumentCaptor<SysUser> captor = ArgumentCaptor.forClass(SysUser.class);
        verify(sysUserMapper, org.mockito.Mockito.atLeastOnce()).updateById(captor.capture());
        // 两次 updateById：一次升级 BCrypt hash，一次刷新最后登录时间
        String upgraded = captor.getAllValues().stream()
                .map(SysUser::getPasswordHash)
                .filter(java.util.Objects::nonNull)
                .findFirst()
                .orElse(null);
        // 密码 hash 已被升级为 BCrypt 格式
        assertNotNull(upgraded);
        assertTrue(upgraded.startsWith("$2"), "应升级为 BCrypt: " + upgraded);
        assertNotEquals("legacy-plain-pass", upgraded);
        assertTrue(encoder.matches("legacy-plain-pass", upgraded));
    }

    @Test
    @DisplayName("7. /auth/me 数据源：getCurrentUser 返回用户信息（不含密码）")
    void getCurrentUser() {
        when(sysUserMapper.selectById(1L)).thenReturn(user(encoder.encode("x"), 1));

        CurrentUserVO vo = service.getCurrentUser(1L);
        assertEquals("admin", vo.getUsername());
        assertEquals("ADMIN", vo.getRole());
        assertEquals(1, vo.getStatus());
    }

    @Test
    @DisplayName("getCurrentUser：用户不存在抛业务异常 404")
    void getCurrentUserNotFound() {
        when(sysUserMapper.selectById(99L)).thenReturn(null);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.getCurrentUser(99L));
        assertEquals(404, ex.getCode());
    }

    @Test
    @DisplayName("BCrypt hash 匹配判断（登录成功路径的哈希格式分支）")
    void bcryptHashMatches() {
        SysUser u = user(encoder.encode("Admin@123"), 1);
        assertTrue(Objects.requireNonNull(u.getPasswordHash()).startsWith("$2"));
        when(sysUserMapper.selectOne(any())).thenReturn(u);

        LoginResponse resp = service.login(loginRequest("admin", "Admin@123"), null);
        assertNotNull(resp.getToken());
    }
}


