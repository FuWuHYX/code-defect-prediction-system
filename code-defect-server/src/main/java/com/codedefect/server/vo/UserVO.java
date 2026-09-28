package com.codedefect.server.vo;

import java.time.LocalDateTime;

import lombok.Data;

/** 用户管理视图对象（不含 password_hash） */
@Data
public class UserVO {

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

    private LocalDateTime createTime;
}
