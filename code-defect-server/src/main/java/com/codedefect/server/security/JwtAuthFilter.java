package com.codedefect.server.security;

import java.io.IOException;
import java.util.List;

import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;
import org.springframework.web.filter.OncePerRequestFilter;

import com.codedefect.server.entity.SysUser;
import com.codedefect.server.mapper.SysUserMapper;

import io.jsonwebtoken.Claims;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;

/**
 * JWT 认证过滤器：解析 Authorization: Bearer &lt;token&gt;，
 * 校验通过后将（userId, username, ROLE_xxx）写入 SecurityContext。
 *
 * 安全说明：
 * - JWT 为无状态设计，服务端无法主动吊销已签发 Token，因此每次请求都会按
 *   Token 中的 uid 实时查询 sys_user：
 *     · 用户不存在（含逻辑删除，@TableLogic 已自动过滤 is_deleted=1）→ 不放行；
 *     · status != 1（被禁用）→ 不放行；
 *   两者均不设置 Authentication，由 SecurityConfig 统一返回 401，
 *   从而保证「禁用用户 / 已删除用户」的旧 Token 立即失效，无需 Redis 黑名单。
 * - 角色不取 Token claims，而以数据库当前值为准，避免角色变更后旧 Token 越权。
 */
@Component
@RequiredArgsConstructor
public class JwtAuthFilter extends OncePerRequestFilter {

    /** sys_user.status = 1 表示启用 */
    private static final Integer STATUS_ENABLED = 1;

    private final JwtUtil jwtUtil;
    private final SysUserMapper sysUserMapper;

    @Override
    protected void doFilterInternal(HttpServletRequest request,
                                    HttpServletResponse response,
                                    FilterChain filterChain) throws ServletException, IOException {
        String header = request.getHeader("Authorization");
        if (StringUtils.hasText(header) && header.startsWith("Bearer ")
                && SecurityContextHolder.getContext().getAuthentication() == null) {
            Claims claims = jwtUtil.parseToken(header.substring(7));
            if (claims != null) {
                SysUser user = loadActiveUser(jwtUtil.getUserId(claims));
                if (user != null) {
                    LoginUser principal = new LoginUser(
                            user.getId(), user.getUsername(), user.getRole());
                    UsernamePasswordAuthenticationToken authentication =
                            new UsernamePasswordAuthenticationToken(
                                    principal, null,
                                    List.of(new SimpleGrantedAuthority(
                                            "ROLE_" + principal.getRole())));
                    SecurityContextHolder.getContext().setAuthentication(authentication);
                }
            }
        }
        filterChain.doFilter(request, response);
    }

    /** 按 uid 查库并校验存在 + 未删除 + 已启用；不满足返回 null（视为未认证）。 */
    private SysUser loadActiveUser(Long userId) {
        if (userId == null) {
            return null;
        }
        SysUser user = sysUserMapper.selectById(userId);
        if (user == null || !STATUS_ENABLED.equals(user.getStatus())) {
            return null;
        }
        return user;
    }
}
