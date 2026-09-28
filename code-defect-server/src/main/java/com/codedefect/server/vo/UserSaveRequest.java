package com.codedefect.server.vo;

import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import lombok.Data;

/**
 * 用户新增 / 编辑请求。
 * - 新增：username 必填且唯一，password 必填（首次设置）；
 * - 编辑：username 不可修改，password 缺省则不更新。
 */
@Data
public class UserSaveRequest {

    /** 仅新增时必填；编辑时后端忽略该字段 */
    @Size(max = 50, message = "用户名长度不能超过 50")
    private String username;

    /** 仅新增时必填；编辑时缺省表示不修改密码（长度/弱密码规则见 PasswordPolicy） */
    @Size(min = 8, max = 64, message = "密码长度需在 8~64 位之间")
    private String password;

    private String nickname;

    @Email(message = "邮箱格式不正确")
    @Size(max = 100, message = "邮箱长度不能超过 100")
    private String email;

    /** 手机号：11 位中国大陆手机号，全局唯一（格式由 Service 二次校验） */
    @Size(max = 20, message = "手机号长度不能超过 20")
    private String phone;

    @Pattern(regexp = "ADMIN|USER", message = "角色仅支持 ADMIN / USER")
    private String role;

    /** 1 启用 / 0 禁用，缺省新增为 1 */
    private Integer status;

    /** 头像URL：外链或上传接口返回的 /uploads/avatars/xxx.png */
    @Size(max = 500, message = "头像地址长度不能超过 500")
    private String avatar;

    /** 性别：0未知 1男 2女，缺省新增为 0 */
    @Min(value = 0, message = "性别取值不合法")
    @Max(value = 2, message = "性别取值不合法")
    private Integer gender;
}
