package com.codedefect.server.vo;

import java.time.LocalDateTime;

import lombok.Data;

/** 当前登录用户信息（/api/auth/me 与个人中心通用，不含 password_hash） */
@Data
public class CurrentUserVO {

    private Long id;

    private String username;

    private String nickname;

    private String email;

    /** 手机号（中国大陆 11 位） */
    private String phone;

    /** 头像URL：外链或后端上传文件 */
    private String avatar;

    /** 性别：0未知 1男 2女 */
    private Integer gender;

    private String role;

    /** 1 启用 / 0 禁用 */
    private Integer status;

    private LocalDateTime lastLoginTime;

    /** 最后登录IP */
    private String lastLoginIp;

    /** 累计登录成功次数 */
    private Integer loginCount;

    /** 账号注册时间 */
    private LocalDateTime createTime;

    /** 资料最近更新时间 */
    private LocalDateTime updateTime;
}
