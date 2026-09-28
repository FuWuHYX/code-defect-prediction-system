package com.codedefect.server.service;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.vo.CurrentUserVO;
import com.codedefect.server.vo.ProfileUpdateRequest;
import com.codedefect.server.vo.PasswordChangeRequest;
import com.codedefect.server.vo.UserSaveRequest;
import com.codedefect.server.vo.UserVO;

/**
 * 用户管理服务（仅 ADMIN 的 CRUD）与个人中心（当前用户自助）。
 */
public interface UserService {

    /** 分页查询：username 模糊、role / status 精确筛选 */
    PageResult<UserVO> page(Long page, Long size, String username, String role, Integer status);

    UserVO getById(Long id);

    /** 新增用户：username / email 唯一校验，密码 BCrypt 加密存储 */
    UserVO create(UserSaveRequest request);

    /** 编辑用户：username 不可修改；password 缺省不更新；role / status 可由 ADMIN 调整 */
    UserVO update(Long id, UserSaveRequest request);

    /** 逻辑删除（is_deleted=1），不物理删除 */
    void delete(Long id);

    /** 启用 / 禁用（status=1/0） */
    UserVO setStatus(Long id, Integer status);

    /** 当前用户信息 */
    CurrentUserVO getProfile(Long userId);

    /** 当前用户修改昵称 / 邮箱（不可自行修改 role） */
    CurrentUserVO updateProfile(Long userId, ProfileUpdateRequest request);

    /** 修改密码：校验旧密码，新密码 BCrypt 加密保存 */
    void changePassword(Long userId, PasswordChangeRequest request);

    /** 当前用户自助注销：逻辑删除（is_deleted=1），管理员账号不可注销 */
    void deactivateMyself(Long userId);
}
