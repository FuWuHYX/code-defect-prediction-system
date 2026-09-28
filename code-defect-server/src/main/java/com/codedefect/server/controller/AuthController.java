package com.codedefect.server.controller;

import com.codedefect.server.common.Result;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.security.SecurityUtils;
import com.codedefect.server.security.WebClientInfo;
import com.codedefect.server.service.AuthService;
import com.codedefect.server.service.UserService;
import com.codedefect.server.vo.CurrentUserVO;
import com.codedefect.server.vo.LoginRequest;
import com.codedefect.server.vo.LoginResponse;
import com.codedefect.server.vo.RegisterRequest;
import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

/**
 * 认证接口（公开端点均在 SecurityConfig 白名单内）：
 * POST /api/auth/register       新用户注册（成功即登录，返回 JWT）
 * POST /api/auth/login          登录（用户名 / 手机号 / 邮箱，成功/失败均写登录日志）
 * GET  /api/auth/check-username 用户名可用性实时检测
 * GET  /api/auth/me             当前登录用户（需登录）
 */
@Slf4j
@RestController
@RequestMapping("/api/auth")
@RequiredArgsConstructor
public class AuthController {

    private final AuthService authService;
    private final UserService userService;

    @PostMapping("/register")
    public Result<LoginResponse> register(@RequestBody RegisterRequest request,
                                          HttpServletRequest httpRequest) {
        return Result.success(authService.register(request, WebClientInfo.from(httpRequest)));
    }

    @PostMapping("/login")
    public Result<LoginResponse> login(@RequestBody LoginRequest request,
                                       HttpServletRequest httpRequest) {
        return Result.success(authService.login(request, WebClientInfo.from(httpRequest)));
    }

    @GetMapping("/check-username")
    public Result<Map<String, Object>> checkUsername(@RequestParam("username") String username) {
        boolean available = authService.isUsernameAvailable(username);
        return Result.success(Map.of("available", available));
    }

    @GetMapping("/me")
    public Result<CurrentUserVO> me() {
        LoginUser current = SecurityUtils.getCurrentUser();
        CurrentUserVO vo = userService.getProfile(current.getUserId());
        return Result.success(vo);
    }
}
