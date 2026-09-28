package com.codedefect.server.service;

import com.codedefect.server.security.WebClientInfo;
import com.codedefect.server.vo.CurrentUserVO;
import com.codedefect.server.vo.LoginRequest;
import com.codedefect.server.vo.LoginResponse;
import com.codedefect.server.vo.RegisterRequest;

/**
 * 认证服务：注册、登录签发 JWT、用户名可用性探测、查询当前用户。
 */
public interface AuthService {

    /**
     * 登录：账号支持用户名 / 手机号 / 邮箱，校验账号状态与密码（兼容旧格式并渐进升级 BCrypt），
     * 成功签发 JWT。无论成功失败均写入 sys_login_log，日志写入失败不影响登录结果。
     */
    LoginResponse login(LoginRequest request, WebClientInfo client);

    /**
     * 注册：校验用户名（5 位以上纯字母唯一）、邮箱/手机号（合法且唯一）、密码复杂度，
     * 建号成功后直接签发 JWT（注册即登录），并写一条成功登录日志。
     */
    LoginResponse register(RegisterRequest request, WebClientInfo client);

    /** 用户名是否可用：格式合法且未被占用时返回 true（供注册页实时检测） */
    boolean isUsernameAvailable(String username);

    /** 根据用户 ID 查询当前用户信息 */
    CurrentUserVO getCurrentUser(Long userId);
}
