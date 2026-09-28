package com.codedefect.server.vo;

import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Size;
import lombok.Data;

/** 个人中心：当前用户修改昵称 / 邮箱（不可修改 role） */
@Data
public class ProfileUpdateRequest {

    @Size(max = 100, message = "昵称长度不能超过 100")
    private String nickname;

    @Email(message = "邮箱格式不正确")
    @Size(max = 100, message = "邮箱长度不能超过 100")
    private String email;

    /** 手机号：11 位中国大陆手机号；空串/ null 表示清空（格式由 Service 二次校验） */
    @Size(max = 20, message = "手机号长度不能超过 20")
    private String phone;

    /** 头像URL：外链或上传接口返回的 /uploads/avatars/xxx.png */
    @Size(max = 500, message = "头像地址长度不能超过 500")
    private String avatar;

    /** 性别：0未知 1男 2女，缺省不修改 */
    @Min(value = 0, message = "性别取值不合法")
    @Max(value = 2, message = "性别取值不合法")
    private Integer gender;
}
