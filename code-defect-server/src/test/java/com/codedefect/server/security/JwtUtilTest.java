package com.codedefect.server.security;

import io.jsonwebtoken.Claims;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@link JwtUtil} 生成 / 解析 / 过期 / 非法 Token 校验。
 */
class JwtUtilTest {

    private static final String SECRET =
            "code-defect-prediction-system-jwt-secret-key-2026-please-change-in-production";

    @Test
    @DisplayName("生成后可解析：subject=username，uid/role 正确")
    void generateAndParseRoundTrip() {
        JwtUtil jwtUtil = new JwtUtil(SECRET, 60_000L);
        String token = jwtUtil.generateToken(36L, "admin", "ADMIN");

        Claims claims = jwtUtil.parseToken(token);
        assertNotNull(claims);
        assertEquals("admin", jwtUtil.getUsername(claims));
        assertEquals(36L, jwtUtil.getUserId(claims));
        assertEquals("ADMIN", jwtUtil.getRole(claims));
        assertTrue(jwtUtil.isValid(token));
    }

    @Test
    @DisplayName("过期 Token 解析返回 null 且 isValid=false")
    void expiredTokenIsInvalid() {
        // expiration 为负数 → 签发即过期
        JwtUtil expired = new JwtUtil(SECRET, -1_000L);
        String token = expired.generateToken(1L, "admin", "ADMIN");

        assertNull(expired.parseToken(token));
        assertFalse(expired.isValid(token));
    }

    @Test
    @DisplayName("非法字符串与伪造 Token 解析返回 null")
    void invalidTokenReturnsNull() {
        JwtUtil jwtUtil = new JwtUtil(SECRET, 60_000L);

        assertNull(jwtUtil.parseToken("not-a-jwt"));
        assertNull(jwtUtil.parseToken(""));
        // 正确结构但用其他 secret 签名
        JwtUtil other = new JwtUtil("another-secret-key-for-signing-tokens-0123456789abcdef", 60_000L);
        String forged = other.generateToken(1L, "hacker", "ADMIN");
        assertNull(jwtUtil.parseToken(forged));
    }
}
