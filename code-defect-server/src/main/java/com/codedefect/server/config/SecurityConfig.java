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
 * - 全量扫描 POST /api/scan/run 仅 ADMIN（跨所有用户项目的系统级批处理）；
 * - 项目的新增/编辑/删除、单项目同步/解析/扫描：登录即可，
 *   数据归属（仅可操作自己创建的项目）统一由 DataScopeService 在接口层收口，
 *   ADMIN 全量、USER 仅本人；
 * - 操作审计日志登录即可访问：ADMIN 看全部，USER 仅能看自己的（Service 强制收口）；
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
                        // Actuator 健康端点：供 8123 服务控制台 Manager 免鉴权探活（仅 health，无敏感细节）
                        "/actuator/health",
                        "/actuator/health/**",
                        // SSE 进度订阅：EventSource 无法携带 Authorization 头，
                        // 放行后由 AnalysisTaskController 手工校验一次性订阅票据（?ticket=）；
                        // 票据由已鉴权的 POST /api/analysis-tasks/*/events-ticket 换取
                        "/api/analysis-tasks/*/events",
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
                                                // 全量自动扫描（跨所有用户项目的批处理入口）：仅 ADMIN
                                                .requestMatchers(HttpMethod.POST, "/api/scan/run")
                                                .hasRole("ADMIN")
                                                // 标签批量清理（破坏性数据操作）：仅 ADMIN
                                                .requestMatchers(HttpMethod.POST, "/api/labels/cleanup-temporary")
                                                .hasRole("ADMIN")
                                                // 模型训练 / 对比实验 / 激活 / 启停（触发 Engine 重操作或改变线上预测模型）：仅 ADMIN
                                                .requestMatchers(HttpMethod.POST,
                                                                "/api/models/train",
                                                                "/api/models/compare",
                                                                "/api/models/semantic/train",
                                                                "/api/models/fusion/train",
                                                                "/api/models/*/activate",
                                                                "/api/models/*/enable",
                                                                "/api/models/*/disable")
                                                .hasRole("ADMIN")
                                                // Final Fusion 训练进度查询：训练入口仅 ADMIN，进度同样仅 ADMIN
                                                .requestMatchers(HttpMethod.GET,
                                                                "/api/models/fusion/tasks/*")
                                                .hasRole("ADMIN")
                                                // 模型物理删除（仅未被预测引用的模型允许）：仅 ADMIN
                                                .requestMatchers(HttpMethod.DELETE, "/api/models/*")
                                                .hasRole("ADMIN")
                                                // SZZ 缺陷标注全流程（分析/审核/写回/项目级标签统计）：仅 ADMIN
                                                .requestMatchers("/api/szz/**")
                                                .hasRole("ADMIN")
                                                // 服务编排（启动/重启后端与 AI 引擎进程）：仅 ADMIN
                                                .requestMatchers("/api/system/services/**")
                                                .hasRole("ADMIN")
                                                // 项目增删改 / 单项目同步、解析、扫描 / 操作日志查询与导出：
                                                // 登录即可，数据归属与「普通用户仅看自己日志」由 Service 层强制收口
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
