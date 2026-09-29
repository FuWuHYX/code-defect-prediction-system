package com.codedefect.server.controller;

import com.codedefect.server.common.Result;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.security.SecurityUtils;
import com.codedefect.server.security.WebClientInfo;
import com.codedefect.server.service.AuthService;
import com.codedefect.server.service.OperationLogService;
import com.codedefect.server.service.UserService;
import com.codedefect.server.vo.CurrentUserVO;
import com.codedefect.server.vo.LoginRequest;
import com.codedefect.server.vo.LoginResponse;
import com.codedefect.server.vo.RegisterRequest;
import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.util.StringUtils;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 认证接口（公开端点均在 SecurityConfig 白名单内）：
 * POST /api/auth/register       新用户注册（成功即登录，返回 JWT）
 * POST /api/auth/login          登录（用户名 / 手机号 / 邮箱，成功/失败均写操作日志）
 * POST /api/auth/logout         登出（JWT 无状态，服务端仅记录审计日志）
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
    private final OperationLogService operationLogService;

    @PostMapping("/register")
    public Result<LoginResponse> register(@RequestBody RegisterRequest request,
                                          HttpServletRequest httpRequest) {
        WebClientInfo client = WebClientInfo.from(httpRequest);
        long start = System.currentTimeMillis();
        try {
            LoginResponse response = authService.register(request, client);
            writeAuthLog("REGISTER", response.getUserId(), response.getUsername(),
                    "SUCCESS", null, httpRequest, client, start);
            return Result.success(response);
        } catch (RuntimeException e) {
            writeAuthLog("REGISTER", null, request.getUsername(),
                    "FAIL", e.getMessage(), httpRequest, client, start);
            throw e;
        }
    }

    @PostMapping("/login")
    public Result<LoginResponse> login(@RequestBody LoginRequest request,
                                       HttpServletRequest httpRequest) {
        WebClientInfo client = WebClientInfo.from(httpRequest);
        long start = System.currentTimeMillis();
        String account = StringUtils.hasText(request.getAccount()) ? request.getAccount() : request.getUsername();
        try {
            LoginResponse response = authService.login(request, client);
            writeAuthLog("LOGIN", response.getUserId(), response.getUsername(),
                    "SUCCESS", null, httpRequest, client, start);
            return Result.success(response);
        } catch (RuntimeException e) {
            writeAuthLog("LOGIN", null, account, "FAIL", e.getMessage(), httpRequest, client, start);
            throw e;
        }
    }

    /**
     * 登出：JWT 为无状态令牌，服务端无需失效处理，仅记录审计日志；
     * 前端负责清除本地 Token 并跳转登录页。
     */
    @PostMapping("/logout")
    public Result<Void> logout(HttpServletRequest httpRequest) {
        WebClientInfo client = WebClientInfo.from(httpRequest);
        LoginUser current = SecurityUtils.getCurrentUser();
        writeAuthLog("LOGOUT", current.getUserId(), current.getUsername(),
                "SUCCESS", null, httpRequest, client, System.currentTimeMillis());
        return Result.success();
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

    /** 登录 / 注册 / 登出在匿名链路上无法走 AOP（登录时尚无认证上下文），显式落审计日志 */
    private void writeAuthLog(String operation,
                              Long userId,
                              String username,
                              String resultStatus,
                              String errorMsg,
                              HttpServletRequest httpRequest,
                              WebClientInfo client,
                              long startMillis) {
        try {
            SysOperationLog entity = new SysOperationLog();
            entity.setUserId(userId);
            entity.setUsername(truncate(username, 50));
            entity.setOperation(operation);
            entity.setModule("AUTH");
            entity.setRequestMethod("POST");
            entity.setRequestUri(httpRequest.getRequestURI());
            entity.setResultStatus(resultStatus);
            entity.setErrorMsg(truncate(errorMsg, 2000));
            entity.setIp(client == null ? null : client.ip());
            entity.setUserAgent(client == null ? null : client.userAgent());
            entity.setCostMs(System.currentTimeMillis() - startMillis);
            entity.setOperationTime(LocalDateTime.now());
            operationLogService.record(entity);
        } catch (Exception e) {
            log.warn("认证审计日志落库失败 operation={} reason={}", operation, e.getMessage());
        }
    }

    private String truncate(String value, int maxLength) {
        if (value == null) {
            return null;
        }
        return value.length() <= maxLength ? value : value.substring(0, maxLength);
    }
}
