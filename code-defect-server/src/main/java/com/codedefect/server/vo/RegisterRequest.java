package com.codedefect.server.vo;

import lombok.Data;

/**
 * 注册请求。
 * username：5 位以上纯字母；account 为邮箱或中国大陆手机号（后端识别）；
 * password 需满足 PasswordPolicy（长度 8~64，至少两类字符）。
 * 字段格式在 Service 内统一校验（错误信息需区分中文字段名，故不使用 Bean Validation）。
 */
@Data
public class RegisterRequest {

    private String username;

    /** 邮箱或手机号（自动识别） */
    private String account;

    private String password;
}
