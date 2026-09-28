package com.codedefect.server.security;

import java.nio.charset.StandardCharsets;
import java.util.Date;
import java.util.Map;

import javax.crypto.SecretKey;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import io.jsonwebtoken.Claims;
import io.jsonwebtoken.ExpiredJwtException;
import io.jsonwebtoken.JwtException;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import lombok.extern.slf4j.Slf4j;

/**
 * JWT 工具类：生成 / 解析 / 过期校验。
 *
 * secret 与有效期来自 application.yml（jwt.secret / jwt.expiration），不硬编码在业务代码。
 * Payload 携带：sub=username、uid=用户ID、role=角色。
 */
@Slf4j
@Component
public class JwtUtil {

    private final SecretKey key;

    private final long expirationMillis;

    public JwtUtil(@Value("${jwt.secret}") String secret,
                   @Value("${jwt.expiration:86400000}") long expirationMillis) {
        this.key = Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
        this.expirationMillis = expirationMillis;
    }

    /** 生成 Token（subject=username，含 uid / role） */
    public String generateToken(Long userId, String username, String role) {
        Date now = new Date();
        return Jwts.builder()
                .subject(username)
                .claims(Map.of(
                        "uid", userId,
                        "role", role
                ))
                .issuedAt(now)
                .expiration(new Date(now.getTime() + expirationMillis))
                .signWith(key)
                .compact();
    }

    /** 解析 Token，非法 / 过期返回 null（由调用方决定 401 语义） */
    public Claims parseToken(String token) {
        try {
            return Jwts.parser()
                    .verifyWith(key)
                    .build()
                    .parseSignedClaims(token)
                    .getPayload();
        } catch (ExpiredJwtException e) {
            log.debug("JWT 已过期: {}", e.getMessage());
        } catch (JwtException | IllegalArgumentException e) {
            log.debug("JWT 非法: {}", e.getMessage());
        }
        return null;
    }

    /** Token 是否有效（未过期且签名合法） */
    public boolean isValid(String token) {
        return parseToken(token) != null;
    }

    public Long getUserId(Claims claims) {
        Object uid = claims.get("uid");
        return uid == null ? null : Long.valueOf(uid.toString());
    }

    public String getRole(Claims claims) {
        Object role = claims.get("role");
        return role == null ? null : role.toString();
    }

    public String getUsername(Claims claims) {
        return claims.getSubject();
    }
}
