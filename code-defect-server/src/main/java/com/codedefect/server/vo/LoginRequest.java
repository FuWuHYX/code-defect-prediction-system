package com.codedefect.server.vo;

import lombok.Data;

/**
 * 登录请求。
 * account 支持用户名 / 手机号 / 邮箱三选一，由后端自动识别；
 * username 保留用于兼容旧版前端（二选一非空即可）。
 */
@Data
public class LoginRequest {

    /** 登录账号：用户名 / 手机号 / 邮箱 */
    private String account;

    /** 旧版前端仍传 username，account 为空时回退使用 */
    private String username;

    /** 明文密码（服务端使用 BCrypt 比对，不落盘） */
    private String password;
}
