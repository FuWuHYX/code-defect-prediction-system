package com.codedefect.server.security;

import lombok.AllArgsConstructor;
import lombok.Data;

/**
 * SecurityContext 中的当前登录用户（由 JwtAuthFilter 从 Token 解析而来）。
 */
@Data
@AllArgsConstructor
public class LoginUser {

    private Long userId;

    private String username;

    private String role;

    /** 角色 Role 常量 */
    public static final String ROLE_ADMIN = "ADMIN";
    public static final String ROLE_USER = "USER";
}
