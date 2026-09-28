package com.codedefect.server.security;

import org.springframework.security.core.context.SecurityContextHolder;

/**
 * 从 SecurityContext 获取当前登录用户的静态工具。
 * 仅在受保护的接口内调用（此时必有认证信息）。
 */
public final class SecurityUtils {

    private SecurityUtils() {
    }

    public static LoginUser getCurrentUser() {
        Object principal = SecurityContextHolder.getContext().getAuthentication().getPrincipal();
        if (principal instanceof LoginUser loginUser) {
            return loginUser;
        }
        throw new IllegalStateException("当前上下文无登录用户");
    }

    public static boolean isAdmin() {
        return LoginUser.ROLE_ADMIN.equals(getCurrentUser().getRole());
    }
}
