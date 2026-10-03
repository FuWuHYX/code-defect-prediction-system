package com.codedefect.server.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.IPage;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.codedefect.server.common.PageResult;
import com.codedefect.server.entity.SysUser;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.SysUserMapper;
import com.codedefect.server.security.AccountRules;
import com.codedefect.server.security.PasswordPolicy;
import com.codedefect.server.security.SecurityUtils;
import com.codedefect.server.service.UserService;
import com.codedefect.server.vo.CurrentUserVO;
import com.codedefect.server.vo.ProfileUpdateRequest;
import com.codedefect.server.vo.PasswordChangeRequest;
import com.codedefect.server.vo.UserSaveRequest;
import com.codedefect.server.vo.UserVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

/**
 * 用户服务实现。
 * 约定：role 仅支持 ADMIN / USER；status 1=启用 0=禁用；
 * username 创建后不可修改；email 全局唯一（启用中的用户之间）；
 * 密码一律 BCrypt 加密存储，任何接口不返回 password_hash。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class UserServiceImpl implements UserService {

    private final SysUserMapper sysUserMapper;
    private final PasswordEncoder passwordEncoder;

    @Override
    public PageResult<UserVO> page(Long page, Long size, String username, String role, Integer status) {
        long safePage = page == null || page < 1 ? 1 : page;
        long safeSize = size == null || size < 1 ? 10 : Math.min(size, 100);

        LambdaQueryWrapper<SysUser> wrapper = new LambdaQueryWrapper<SysUser>()
                .like(StringUtils.hasText(username), SysUser::getUsername, username)
                .eq(StringUtils.hasText(role), SysUser::getRole, role)
                .eq(status != null, SysUser::getStatus, status)
                .orderByDesc(SysUser::getCreateTime);

        IPage<SysUser> result = sysUserMapper.selectPage(new Page<>(safePage, safeSize), wrapper);
        IPage<UserVO> converted = result.convert(this::toVO);
        return PageResult.of(converted);
    }

    @Override
    public UserVO getById(Long id) {
        SysUser user = requireUser(id);
        return toVO(user);
    }

    @Override
    public UserVO create(UserSaveRequest request) {
        if (!StringUtils.hasText(request.getUsername())) {
            throw new BusinessException(400, "用户名不能为空");
        }
        // 新增与修改密码共用同一份弱密码规则（长度 8~64 + 弱密码黑名单）
        PasswordPolicy.validate(request.getPassword(), "密码");
        if (StringUtils.hasText(request.getRole())
                && !"ADMIN".equals(request.getRole()) && !"USER".equals(request.getRole())) {
            throw new BusinessException(400, "角色仅支持 ADMIN / USER");
        }
        requireUsernameFree(request.getUsername(), null);
        requireEmailFree(request.getEmail(), null);
        requirePhoneFree(request.getPhone(), null);

        SysUser user = new SysUser();
        user.setUsername(request.getUsername().trim());
        user.setPasswordHash(passwordEncoder.encode(request.getPassword()));
        user.setNickname(request.getNickname());
        user.setEmail(normalizeEmail(request.getEmail()));
        user.setPhone(normalizePhone(request.getPhone()));
        user.setAvatar(request.getAvatar());
        user.setGender(request.getGender() == null ? 0 : request.getGender());
        user.setRole(StringUtils.hasText(request.getRole()) ? request.getRole() : "USER");
        user.setStatus(request.getStatus() == null ? 1 : request.getStatus());
        sysUserMapper.insert(user);
        return toVO(requireUser(user.getId()));
    }

    @Override
    public UserVO update(Long id, UserSaveRequest request) {
        SysUser user = requireUser(id);
        // username 创建后不可修改
        if (StringUtils.hasText(request.getUsername())
                && !request.getUsername().trim().equals(user.getUsername())) {
            throw new BusinessException(400, "用户名创建后不可修改");
        }
        if (StringUtils.hasText(request.getRole())
                && !"ADMIN".equals(request.getRole()) && !"USER".equals(request.getRole())) {
            throw new BusinessException(400, "角色仅支持 ADMIN / USER");
        }
        requireEmailFree(request.getEmail(), id);
        requirePhoneFree(request.getPhone(), id);

        // 防止降级 / 禁用最后一个启用中的 ADMIN，导致系统失去管理员
        boolean willLoseAdmin = "ADMIN".equals(user.getRole())
                && (("USER".equals(request.getRole()))
                    || Integer.valueOf(0).equals(request.getStatus()));
        if (willLoseAdmin && countEnabledAdmins(id) == 0) {
            throw new BusinessException(409, "系统至少需要保留一个启用中的管理员");
        }

        // 语义：字段未传（null）不修改；显式传空串表示清空
        // （邮箱/手机号空串经 normalize 归一为 null 落库）。updateById 的
        // NOT_NULL 策略会跳过 null，无法表达「清空」，故改用显式 set。
        LambdaUpdateWrapper<SysUser> wrapper = new LambdaUpdateWrapper<SysUser>()
                .eq(SysUser::getId, id)
                .set(request.getNickname() != null, SysUser::getNickname, request.getNickname())
                .set(request.getEmail() != null, SysUser::getEmail, normalizeEmail(request.getEmail()))
                .set(request.getPhone() != null, SysUser::getPhone, normalizePhone(request.getPhone()))
                .set(request.getAvatar() != null, SysUser::getAvatar, request.getAvatar());
        if (request.getGender() != null) {
            wrapper.set(SysUser::getGender, request.getGender());
        }
        if (StringUtils.hasText(request.getRole())) {
            wrapper.set(SysUser::getRole, request.getRole());
        }
        if (request.getStatus() != null) {
            wrapper.set(SysUser::getStatus, request.getStatus());
        }
        if (StringUtils.hasText(request.getPassword())) {
            PasswordPolicy.validate(request.getPassword(), "密码");
            wrapper.set(SysUser::getPasswordHash, passwordEncoder.encode(request.getPassword()));
        }
        sysUserMapper.update(null, wrapper);
        return toVO(requireUser(id));
    }

    @Override
    public void delete(Long id) {
        SysUser user = requireUser(id);
        if (id.equals(SecurityUtils.getCurrentUser().getUserId())) {
            throw new BusinessException(400, "不能删除当前登录账号");
        }
        if ("ADMIN".equals(user.getRole()) && countEnabledAdmins(id) == 0) {
            throw new BusinessException(409, "系统至少需要保留一个启用中的管理员");
        }
        sysUserMapper.deleteById(id);
    }

    @Override
    public void deactivateMyself(Long userId) {
        SysUser user = requireUser(userId);
        if ("ADMIN".equals(user.getRole())) {
            throw new BusinessException(400, "系统管理员账号不可注销");
        }
        // 逻辑删除：MyBatis-Plus @TableLogic 自动执行 UPDATE is_deleted=1
        sysUserMapper.deleteById(userId);
        log.info("用户自助注销成功，账号已逻辑删除：userId={}, username={}", userId, user.getUsername());
    }

    @Override
    public UserVO setStatus(Long id, Integer status) {
        if (status == null || (status != 0 && status != 1)) {
            throw new BusinessException(400, "status 仅支持 0（禁用）/ 1（启用）");
        }
        SysUser user = requireUser(id);
        if (status == 0 && id.equals(SecurityUtils.getCurrentUser().getUserId())) {
            throw new BusinessException(400, "不能禁用当前登录账号");
        }
        if (status == 0 && "ADMIN".equals(user.getRole())
                && countEnabledAdmins(id) == 0) {
            throw new BusinessException(409, "系统至少需要保留一个启用中的管理员");
        }
        SysUser update = new SysUser();
        update.setId(id);
        update.setStatus(status);
        sysUserMapper.updateById(update);
        return toVO(requireUser(id));
    }

    @Override
    public CurrentUserVO getProfile(Long userId) {
        SysUser user = requireUser(userId);
        CurrentUserVO vo = new CurrentUserVO();
        vo.setId(user.getId());
        vo.setUsername(user.getUsername());
        vo.setNickname(user.getNickname());
        vo.setEmail(user.getEmail());
        vo.setPhone(user.getPhone());
        vo.setAvatar(user.getAvatar());
        vo.setGender(user.getGender());
        vo.setRole(user.getRole());
        vo.setStatus(user.getStatus());
        vo.setLastLoginTime(user.getLastLoginTime());
        vo.setLastLoginIp(user.getLastLoginIp());
        vo.setLoginCount(user.getLoginCount());
        vo.setCreateTime(user.getCreateTime());
        vo.setUpdateTime(user.getUpdateTime());
        return vo;
    }

    @Override
    public CurrentUserVO updateProfile(Long userId, ProfileUpdateRequest request) {
        requireUser(userId);
        requireEmailFree(request.getEmail(), userId);
        requirePhoneFree(request.getPhone(), userId);

        // 仅允许修改昵称 / 邮箱 / 手机号 / 头像 / 性别，禁止自行修改 role。
        // 语义：字段未传（null）不修改；显式传空串表示清空
        // （邮箱/手机号空串经 normalize 归一为 null 落库）。updateById 的
        // NOT_NULL 策略会跳过 null，无法表达「清空」，故改用显式 set。
        LambdaUpdateWrapper<SysUser> wrapper = new LambdaUpdateWrapper<SysUser>()
                .eq(SysUser::getId, userId)
                .set(request.getNickname() != null, SysUser::getNickname, request.getNickname())
                .set(request.getEmail() != null, SysUser::getEmail, normalizeEmail(request.getEmail()))
                .set(request.getPhone() != null, SysUser::getPhone, normalizePhone(request.getPhone()))
                .set(request.getAvatar() != null, SysUser::getAvatar, request.getAvatar());
        if (request.getGender() != null) {
            wrapper.set(SysUser::getGender, request.getGender());
        }
        sysUserMapper.update(null, wrapper);
        return getProfile(userId);
    }

    @Override
    public void changePassword(Long userId, PasswordChangeRequest request) {
        SysUser user = requireUser(userId);
        String hash = user.getPasswordHash();
        boolean oldOk;
        if (hash != null && (hash.startsWith("$2a$") || hash.startsWith("$2b$") || hash.startsWith("$2y$"))) {
            oldOk = passwordEncoder.matches(request.getOldPassword(), hash);
        } else {
            oldOk = hash != null && hash.equals(request.getOldPassword());
        }
        if (!oldOk) {
            throw new BusinessException(400, "旧密码错误");
        }
        // 新密码与新增用户使用同一份弱密码规则
        PasswordPolicy.validate(request.getNewPassword(), "新密码");
        SysUser update = new SysUser();
        update.setId(userId);
        update.setPasswordHash(passwordEncoder.encode(request.getNewPassword()));
        sysUserMapper.updateById(update);
    }

    /* ---------------- 私有辅助 ---------------- */

    /** email 归一化：空白 -> null，非空去首尾空格（与唯一校验口径一致） */
    private String normalizeEmail(String email) {
        return StringUtils.hasText(email) ? email.trim() : null;
    }

    /** 手机号归一化：空白 -> null，非空去首尾空格（格式见 requirePhoneFree） */
    private String normalizePhone(String phone) {
        return StringUtils.hasText(phone) ? phone.trim() : null;
    }

    /** 统计除 excludeId 外、启用中的 ADMIN 数量（@TableLogic 自动排除已删除） */
    private long countEnabledAdmins(Long excludeId) {
        Long count = sysUserMapper.selectCount(new LambdaQueryWrapper<SysUser>()
                .eq(SysUser::getRole, "ADMIN")
                .eq(SysUser::getStatus, 1)
                .ne(excludeId != null, SysUser::getId, excludeId));
        return count == null ? 0 : count;
    }

    private SysUser requireUser(Long id) {
        SysUser user = sysUserMapper.selectById(id);
        if (user == null) {
            throw new BusinessException(404, "用户不存在或已被删除");
        }
        return user;
    }

    /** username 唯一（excludeId 用于编辑排除自身） */
    private void requireUsernameFree(String username, Long excludeId) {
        if (!StringUtils.hasText(username)) {
            return;
        }
        SysUser exists = sysUserMapper.selectOne(
                new LambdaQueryWrapper<SysUser>().eq(SysUser::getUsername, username.trim()));
        if (exists != null && !exists.getId().equals(excludeId)) {
            throw new BusinessException(409, "用户名已存在");
        }
    }

    /** email 唯一（空值不校验） */
    private void requireEmailFree(String email, Long excludeId) {
        if (!StringUtils.hasText(email)) {
            return;
        }
        String normalized = email.trim();
        if (!AccountRules.isEmail(normalized)) {
            throw new BusinessException(400, "邮箱格式不正确");
        }
        SysUser exists = sysUserMapper.selectOne(
                new LambdaQueryWrapper<SysUser>().eq(SysUser::getEmail, normalized));
        if (exists != null && !exists.getId().equals(excludeId)) {
            throw new BusinessException(409, "邮箱已被其他用户使用");
        }
    }

    /** 手机号格式 + 唯一（空值不校验，用于清空场景） */
    private void requirePhoneFree(String phone, Long excludeId) {
        if (!StringUtils.hasText(phone)) {
            return;
        }
        String normalized = phone.trim();
        if (!AccountRules.isPhone(normalized)) {
            throw new BusinessException(400, "手机号格式不正确（需为 1 开头的 11 位大陆手机号）");
        }
        SysUser exists = sysUserMapper.selectOne(
                new LambdaQueryWrapper<SysUser>().eq(SysUser::getPhone, normalized));
        if (exists != null && !exists.getId().equals(excludeId)) {
            throw new BusinessException(409, "手机号已被其他用户使用");
        }
    }

    private UserVO toVO(SysUser user) {
        UserVO vo = new UserVO();
        vo.setId(user.getId());
        vo.setUsername(user.getUsername());
        vo.setNickname(user.getNickname());
        vo.setEmail(user.getEmail());
        vo.setPhone(user.getPhone());
        vo.setAvatar(user.getAvatar());
        vo.setGender(user.getGender());
        vo.setRole(user.getRole());
        vo.setStatus(user.getStatus());
        vo.setLastLoginTime(user.getLastLoginTime());
        vo.setCreateTime(user.getCreateTime());
        return vo;
    }
}
