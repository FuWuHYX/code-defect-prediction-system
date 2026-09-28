package com.codedefect.server.config;

import java.nio.charset.StandardCharsets;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.MediaType;
import org.springframework.http.HttpMethod;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;

import com.codedefect.server.security.JwtAuthFilter;

import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;

/**
 * Spring Security 配置（JWT 无状态认证）。
 *
 * 白名单：登录、健康检查、接口文档；其余 /api/** 需登录。
 * 角色规则：
 * - /api/users/**（用户管理）仅 ADMIN；
 * - /api/users/profile 与 /api/users/password 任何登录用户可用；
 * - 项目管理写操作（POST/PUT/DELETE /api/projects**）与 Git 同步
 * （POST /api/projects/{id}/sync）仅 ADMIN；
 * - 预测 / 解释 / 查询等其余业务接口登录即可（USER 可用）。
 * 401 / 403 统一返回 Result JSON，供前端 Axios 拦截器识别跳转登录页。
 */
@Configuration
@EnableWebSecurity
@RequiredArgsConstructor
public class SecurityConfig {

        /**
         * 接口文档与公开接口白名单路径。
         */
        private static final String[] PUBLIC_WHITELIST = {
                        "/api/auth/login",
                        "/api/auth/register",
                        "/api/auth/check-username",
                        "/api/system/health",
                        "/api/system/engine-health",
                        "/doc.html",
                        "/doc.html/**",
                        "/webjars/**",
                        "/swagger-ui/**",
                        "/swagger-ui.html",
                        "/v3/api-docs/**",
                        "/v3/api-docs",
                        "/favicon.ico",
                        "/error",
                        // 头像等上传文件的静态访问（不在 /api 下，公开可读）
                        "/uploads/**"
        };

        private final JwtAuthFilter jwtAuthFilter;

        @Bean
        public PasswordEncoder passwordEncoder() {
                return new BCryptPasswordEncoder();
        }

        @Bean
        public SecurityFilterChain securityFilterChain(HttpSecurity http) throws Exception {
                http
                                // 前后端分离 + JWT 无状态，关闭 CSRF
                                .csrf(csrf -> csrf.disable())
                                .sessionManagement(session -> session
                                                .sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                                .authorizeHttpRequests(auth -> auth
                                                // 公开接口白名单
                                                .requestMatchers(PUBLIC_WHITELIST).permitAll()
                                                // 个人中心（改资料、改密码、传头像）：任何登录用户
                                                .requestMatchers("/api/users/profile",
                                                                "/api/users/password",
                                                                "/api/users/avatar")
                                                .hasAnyRole("ADMIN", "USER")
                                                // 用户管理：仅 ADMIN
                                                .requestMatchers("/api/users/**").hasRole("ADMIN")
                                                // 项目管理写操作（新增/修改/删除）：仅 ADMIN
                                                .requestMatchers(HttpMethod.POST, "/api/projects").hasRole("ADMIN")
                                                .requestMatchers(HttpMethod.PUT, "/api/projects/**").hasRole("ADMIN")
                                                .requestMatchers(HttpMethod.DELETE, "/api/projects/**").hasRole("ADMIN")
                                                // Git Clone / Pull / Sync（后台重操作）：仅 ADMIN
                                                .requestMatchers(HttpMethod.POST, "/api/projects/*/sync")
                                                .hasRole("ADMIN")
                                                // 标签批量清理（破坏性数据操作）：仅 ADMIN
                                                .requestMatchers(HttpMethod.POST, "/api/labels/cleanup-temporary")
                                                .hasRole("ADMIN")
                                                // 模型训练 / 对比实验（触发 Engine 长耗时重操作）：仅 ADMIN
                                                .requestMatchers(HttpMethod.POST,
                                                                "/api/models/train",
                                                                "/api/models/compare",
                                                                "/api/models/semantic/train")
                                                .hasRole("ADMIN")
                                                // 预测 / 解释 / 查询等其余业务接口：登录即可（USER 可用）
                                                .requestMatchers("/api/**").authenticated()
                                                .anyRequest().authenticated())
                                .exceptionHandling(handling -> handling
                                                // 未登录 / Token 缺失、过期、非法 → 401
                                                .authenticationEntryPoint((request, response, ex) -> writeJson(response,
                                                                401, "未登录或登录状态已失效，请重新登录"))
                                                // 已登录但权限不足（如 USER 访问用户管理）→ 403
                                                .accessDeniedHandler((request, response, ex) -> writeJson(response, 403,
                                                                "无权限访问该资源")))
                                // 不使用默认登录页 / Basic 弹窗
                                .formLogin(form -> form.disable())
                                .httpBasic(basic -> basic.disable())
                                // JWT 过滤器插在用户名密码过滤器之前
                                .addFilterBefore(jwtAuthFilter, UsernamePasswordAuthenticationFilter.class);

                return http.build();
        }

        /** 以统一 Result 结构输出 401 / 403 JSON */
        private void writeJson(HttpServletResponse response, int code, String message) {
                try {
                        response.setStatus(code);
                        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
                        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
                        response.getWriter().write(
                                        "{\"code\":" + code + ",\"message\":\"" + message + "\",\"data\":null}");
                } catch (Exception ignored) {
                        // 响应流写失败时无需再处理
                }
        }
}
