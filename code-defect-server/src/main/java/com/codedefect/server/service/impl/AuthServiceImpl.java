package com.codedefect.server.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.codedefect.server.entity.SysUser;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.SysUserMapper;
import com.codedefect.server.security.AccountRules;
import com.codedefect.server.security.JwtUtil;
import com.codedefect.server.security.PasswordPolicy;
import com.codedefect.server.security.WebClientInfo;
import com.codedefect.server.service.AuthService;
import com.codedefect.server.vo.CurrentUserVO;
import com.codedefect.server.vo.LoginRequest;
import com.codedefect.server.vo.LoginResponse;
import com.codedefect.server.vo.RegisterRequest;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;

/**
 * 认证服务实现。
 *
 * 登录：账号框支持用户名 / 手机号 / 邮箱，按内容自动识别后取对应字段查询。
 * 登录聚合信息（最后登录时间 / 最后登录 IP / 累计成功次数）直接维护在 sys_user 中，
 * 不再单独维护登录日志明细表。
 *
 * 密码校验策略（兼容存量数据，不破坏已有用户）：
 *   1. password_hash 为 BCrypt 格式（$2a$ / $2b$ / $2y$ 开头）→ BCrypt 比对；
 *   2. 其他旧格式（如历史 MD5 / 明文）→ 原值直接比对，命中后立即升级为 BCrypt 存储；
 *   3. 用户不存在与密码错误统一返回“用户名或密码错误”，防止账号枚举。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class AuthServiceImpl implements AuthService {

    private static final String BAD_CREDENTIALS = "用户名或密码错误";

    private final SysUserMapper sysUserMapper;
    private final PasswordEncoder passwordEncoder;
    private final JwtUtil jwtUtil;

    @Override
    public LoginResponse login(LoginRequest request, WebClientInfo client) {
        // account 为新前端字段（用户名/手机号/邮箱），兼容旧前端 username
        String rawAccount = StringUtils.hasText(request.getAccount())
                ? request.getAccount() : request.getUsername();
        String account = rawAccount == null ? null : rawAccount.trim();
        if (!StringUtils.hasText(account)) {
            throw new BusinessException(400, "账号不能为空");
        }
        if (!StringUtils.hasText(request.getPassword())) {
            throw new BusinessException(400, "密码不能为空");
        }

        SysUser user = findLoginUser(account);
        if (user == null) {
            throw new BusinessException(401, BAD_CREDENTIALS);
        }
        if (user.getStatus() == null || user.getStatus() != 1) {
            throw new BusinessException(403, "账号已被禁用，请联系管理员");
        }

        if (!matchesAndUpgrade(user, request.getPassword())) {
            throw new BusinessException(401, BAD_CREDENTIALS);
        }

        // 登录成功：刷新最后登录时间 / IP，累计登录次数 +1
        applyLoginSuccess(user, client);
        return buildLoginResponse(user);
    }

    @Override
    public LoginResponse register(RegisterRequest request, WebClientInfo client) {
        String username = request.getUsername() == null ? null : request.getUsername().trim();
        String account = request.getAccount() == null ? null : request.getAccount().trim();

        // 1. 用户名：5 位以上纯字母（自然不允许 @），且实时唯一
        if (!AccountRules.isUsername(username)) {
            throw new BusinessException(400, "用户名需为 5 位以上纯字母（大小写字母，不含数字与符号）");
        }
        if (sysUserMapper.selectCount(new LambdaQueryWrapper<SysUser>()
                .eq(SysUser::getUsername, username)) > 0) {
            throw new BusinessException(409, "用户名已被使用，请更换");
        }

        // 2. 账号：必须是合法邮箱或手机号，且全局唯一
        if (!StringUtils.hasText(account)) {
            throw new BusinessException(400, "请输入邮箱或手机号");
        }
        boolean emailMode;
        if (AccountRules.isEmail(account)) {
            emailMode = true;
            if (sysUserMapper.selectCount(new LambdaQueryWrapper<SysUser>()
                    .eq(SysUser::getEmail, account)) > 0) {
                throw new BusinessException(409, "邮箱已被注册，请更换或直接登录");
            }
        } else if (AccountRules.isPhone(account)) {
            emailMode = false;
            if (sysUserMapper.selectCount(new LambdaQueryWrapper<SysUser>()
                    .eq(SysUser::getPhone, account)) > 0) {
                throw new BusinessException(409, "手机号已被注册，请更换或直接登录");
            }
        } else {
            throw new BusinessException(400, "请输入正确的邮箱或 11 位手机号");
        }

        // 3. 密码复杂度（长度 8~64 + 至少两类字符 + 弱密码黑名单）
        PasswordPolicy.validate(request.getPassword(), "密码");

        // 4. 建号：默认普通用户、启用状态；昵称先留空由用户在个人中心补全
        SysUser user = new SysUser();
        user.setUsername(username);
        user.setPasswordHash(passwordEncoder.encode(request.getPassword()));
        if (emailMode) {
            user.setEmail(account);
        } else {
            user.setPhone(account);
        }
        user.setGender(0);
        user.setRole("USER");
        user.setStatus(1);
        sysUserMapper.insert(user);

        // 5. 注册即登录：回查拿完整字段后刷新聚合登录信息并签发 JWT
        SysUser saved = sysUserMapper.selectById(user.getId());
        applyLoginSuccess(saved, client);
        return buildLoginResponse(saved);
    }

    @Override
    public boolean isUsernameAvailable(String username) {
        if (!AccountRules.isUsername(username)) {
            return false;
        }
        Long count = sysUserMapper.selectCount(new LambdaQueryWrapper<SysUser>()
                .eq(SysUser::getUsername, username.trim()));
        return count == null || count == 0;
    }

    @Override
    public CurrentUserVO getCurrentUser(Long userId) {
        SysUser user = sysUserMapper.selectById(userId);
        if (user == null) {
            throw new BusinessException(404, "用户不存在或已被删除");
        }
        return toCurrentUserVO(user);
    }

    /** 按账号内容识别类型查询用户：邮箱 → email，手机号 → phone，其余 → username */
    private SysUser findLoginUser(String account) {
        LambdaQueryWrapper<SysUser> wrapper = new LambdaQueryWrapper<>();
        switch (AccountRules.detect(account)) {
            case EMAIL -> {
                // 含 @ 但格式不合法时直接视为查无此人（统一防枚举提示）
                if (!AccountRules.isEmail(account)) {
                    return null;
                }
                wrapper.eq(SysUser::getEmail, account);
            }
            case PHONE -> wrapper.eq(SysUser::getPhone, account);
            default -> wrapper.eq(SysUser::getUsername, account);
        }
        return sysUserMapper.selectOne(wrapper);
    }

    /** 登录 / 注册成功后刷新聚合登录信息（异常仅 warn，不影响主流程） */
    private void applyLoginSuccess(SysUser user, WebClientInfo client) {
        try {
            SysUser update = new SysUser();
            update.setId(user.getId());
            update.setLastLoginTime(LocalDateTime.now());
            update.setLastLoginIp(client == null ? null : client.ip());
            update.setLoginCount((user.getLoginCount() == null ? 0 : user.getLoginCount()) + 1);
            sysUserMapper.updateById(update);
        } catch (Exception e) {
            log.warn("更新登录信息失败: {}", e.getMessage());
        }
    }

    private LoginResponse buildLoginResponse(SysUser user) {
        LoginResponse resp = new LoginResponse();
        resp.setToken(jwtUtil.generateToken(user.getId(), user.getUsername(), user.getRole()));
        resp.setUserId(user.getId());
        resp.setUsername(user.getUsername());
        resp.setNickname(user.getNickname());
        resp.setRole(user.getRole());
        return resp;
    }

    /** 密码校验：BCrypt 或旧格式兼容，命中旧格式时渐进升级为 BCrypt */
    private boolean matchesAndUpgrade(SysUser user, String rawPassword) {
        String hash = user.getPasswordHash();
        if (hash == null || rawPassword == null) {
            return false;
        }
        if (isBcrypt(hash)) {
            return passwordEncoder.matches(rawPassword, hash);
        }
        // 旧格式兼容：原值直接比对，成功后升级为 BCrypt
        if (rawPassword.equals(hash)) {
            log.info("检测到旧格式密码，升级为 BCrypt: userId={}", user.getId());
            SysUser upgrade = new SysUser();
            upgrade.setId(user.getId());
            upgrade.setPasswordHash(passwordEncoder.encode(rawPassword));
            sysUserMapper.updateById(upgrade);
            return true;
        }
        return false;
    }

    private boolean isBcrypt(String hash) {
        return hash.startsWith("$2a$") || hash.startsWith("$2b$") || hash.startsWith("$2y$");
    }

    private CurrentUserVO toCurrentUserVO(SysUser user) {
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
}
