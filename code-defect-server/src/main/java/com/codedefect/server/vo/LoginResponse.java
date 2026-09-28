package com.codedefect.server.vo;

import lombok.Data;

/** 登录响应（不含密码信息） */
@Data
public class LoginResponse {

    private String token;

    private Long userId;

    private String username;

    private String nickname;

    private String role;
}
