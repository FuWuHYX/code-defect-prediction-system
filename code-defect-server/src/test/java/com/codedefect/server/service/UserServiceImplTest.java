package com.codedefect.server.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.codedefect.server.common.PageResult;
import com.codedefect.server.entity.SysUser;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.SysUserMapper;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.service.impl.UserServiceImpl;
import com.codedefect.server.vo.PasswordChangeRequest;
import com.codedefect.server.vo.ProfileUpdateRequest;
import com.codedefect.server.vo.UserSaveRequest;
import com.codedefect.server.vo.UserVO;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link UserServiceImpl} 用户管理与个人中心测试：
 * 新增密码加密、username/email 重复、编辑约束、逻辑删除、禁用启用、
 * 个人资料修改（不可改 role）、修改密码（旧密码校验）。
 */
class UserServiceImplTest {

    private SysUserMapper sysUserMapper;
    private UserServiceImpl service;
    private PasswordEncoder encoder;

    @BeforeEach
    void setUp() {
        sysUserMapper = mock(SysUserMapper.class);
        encoder = new BCryptPasswordEncoder();
        service = new UserServiceImpl(sysUserMapper, encoder);
        // UserServiceImpl#delete/setStatus 会调用 SecurityUtils.getCurrentUser()，
        // 用例以 admin(id=1) 身份操作 id=2 用户，须先构造登录上下文
        LoginUser loginUser = new LoginUser(1L, "admin", LoginUser.ROLE_ADMIN);
        SecurityContextHolder.getContext().setAuthentication(
                new UsernamePasswordAuthenticationToken(loginUser, null, List.of()));
    }

    @AfterEach
    void clearSecurityContext() {
        SecurityContextHolder.clearContext();
    }

    private SysUser dbUser(Long id) {
        SysUser u = new SysUser();
        u.setId(id);
        u.setUsername("user" + id);
        u.setPasswordHash(encoder.encode("old-pass"));
        u.setNickname("昵称" + id);
        u.setEmail("user" + id + "@test.com");
        u.setRole("USER");
        u.setStatus(1);
        return u;
    }

    private UserSaveRequest saveRequest(String username, String password) {
        UserSaveRequest req = new UserSaveRequest();
        req.setUsername(username);
        req.setPassword(password);
        req.setNickname("新昵称");
        req.setEmail(username + "@test.com");
        req.setRole("USER");
        return req;
    }

    @Test
    @DisplayName("11. 新增用户：密码 BCrypt 加密存储，不保存明文")
    void createEncryptsPassword() {
        when(sysUserMapper.selectOne(any())).thenReturn(null);
        when(sysUserMapper.insert(any())).thenAnswer(inv -> {
            SysUser u = inv.getArgument(0);
            u.setId(10L);
            return 1;
        });
        when(sysUserMapper.selectById(10L)).thenAnswer(inv -> {
            SysUser u = dbUser(10L);
            u.setUsername("newuser");
            return u;
        });

        UserVO vo = service.create(saveRequest("newuser", "Plain@123"));

        ArgumentCaptor<SysUser> captor = ArgumentCaptor.forClass(SysUser.class);
        verify(sysUserMapper).insert(captor.capture());
        SysUser inserted = captor.getValue();
        assertNotEquals("Plain@123", inserted.getPasswordHash());
        assertTrue(inserted.getPasswordHash().startsWith("$2"));
        assertTrue(encoder.matches("Plain@123", inserted.getPasswordHash()));
        assertEquals("USER", vo.getRole());
    }

    @Test
    @DisplayName("14. username 重复：新增被拒绝")
    void createDuplicateUsername() {
        when(sysUserMapper.selectOne(any())).thenReturn(dbUser(2L));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(saveRequest("user2", "Plain@123")));
        assertEquals("用户名已存在", ex.getMessage());
    }

    @Test
    @DisplayName("14. email 重复：新增被拒绝")
    void createDuplicateEmail() {
        // 第一次 selectOne（username 查重）无冲突，第二次（email 查重）冲突
        when(sysUserMapper.selectOne(any())).thenReturn(null, dbUser(3L));

        UserSaveRequest req = saveRequest("newuser", "Plain@123");
        req.setEmail("user3@test.com");
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(req));
        assertEquals("邮箱已被其他用户使用", ex.getMessage());
    }

    @Test
    @DisplayName("username 创建后不可修改")
    void updateRejectsUsernameChange() {
        when(sysUserMapper.selectById(2L)).thenReturn(dbUser(2L));

        UserSaveRequest req = saveRequest("other-name", null);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(2L, req));
        assertEquals("用户名创建后不可修改", ex.getMessage());
    }

    @Test
    @DisplayName("编辑 email 排除自身：本人 email 不误报重复")
    void updateOwnEmailAllowed() {
        when(sysUserMapper.selectById(2L)).thenReturn(dbUser(2L));
        // email 查重命中自己（id=2）→ 不算冲突
        when(sysUserMapper.selectOne(any())).thenReturn(dbUser(2L));
        when(sysUserMapper.updateById(any())).thenReturn(1);

        UserSaveRequest req = saveRequest("user2", null);
        req.setEmail("user2@test.com");
        UserVO vo = service.update(2L, req);
        assertEquals("user2", vo.getUsername());
    }

    @Test
    @DisplayName("12. 修改密码成功：新密码 BCrypt 加密保存")
    void changePasswordSuccess() {
        when(sysUserMapper.selectById(2L)).thenReturn(dbUser(2L));
        when(sysUserMapper.updateById(any())).thenReturn(1);

        PasswordChangeRequest req = new PasswordChangeRequest();
        req.setOldPassword("old-pass");
        req.setNewPassword("new-pass-123");
        service.changePassword(2L, req);

        ArgumentCaptor<SysUser> captor = ArgumentCaptor.forClass(SysUser.class);
        verify(sysUserMapper).updateById(captor.capture());
        String newHash = captor.getValue().getPasswordHash();
        assertTrue(newHash.startsWith("$2"));
        assertTrue(encoder.matches("new-pass-123", newHash));
    }

    @Test
    @DisplayName("13. 旧密码错误：修改被拒绝")
    void changePasswordWrongOld() {
        when(sysUserMapper.selectById(2L)).thenReturn(dbUser(2L));

        PasswordChangeRequest req = new PasswordChangeRequest();
        req.setOldPassword("wrong-old");
        req.setNewPassword("new-pass-123");
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.changePassword(2L, req));
        assertEquals("旧密码错误", ex.getMessage());
    }

    @Test
    @DisplayName("个人资料修改：条件 set 更新（未传字段不产生 set 项），DTO 无 role 字段")
    void updateProfileDoesNotTouchRole() {
        when(sysUserMapper.selectById(2L)).thenReturn(dbUser(2L));
        when(sysUserMapper.selectOne(any())).thenReturn(null);
        when(sysUserMapper.update(isNull(), any())).thenReturn(1);

        ProfileUpdateRequest req = new ProfileUpdateRequest();
        req.setNickname("改后的昵称");
        req.setEmail("new-mail@test.com");
        service.updateProfile(2L, req);

        @SuppressWarnings("unchecked")
        ArgumentCaptor<LambdaUpdateWrapper<SysUser>> captor =
                ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(sysUserMapper).update(isNull(), captor.capture());
        Map<String, Object> params = captor.getValue().getParamNameValuePairs();
        // 显式传入的昵称/邮箱参与更新；未传的手机号/头像不产生 set 项；
        // role 不在 ProfileUpdateRequest 中，结构上不可能被该接口修改
        assertEquals(2, params.size());
        assertTrue(params.containsValue("改后的昵称"));
        assertTrue(params.containsValue("new-mail@test.com"));
    }

    @Test
    @DisplayName("分页查询：记录映射与总数透传")
    void pageReturnsMappedRecords() {
        Page<SysUser> page = new Page<>(1, 10, 3);
        page.setRecords(List.of(dbUser(1L), dbUser(2L)));
        when(sysUserMapper.selectPage(any(), any())).thenReturn(page);

        PageResult<UserVO> result = service.page(1L, 10L, null, null, null);
        assertEquals(3L, result.getTotal());
        assertEquals(2, result.getRecords().size());
        assertEquals("user1", result.getRecords().get(0).getUsername());
    }

    @Test
    @DisplayName("删除走 MP 逻辑删除（deleteById），禁用启用校验 status 取值")
    void deleteAndStatus() {
        when(sysUserMapper.selectById(2L)).thenReturn(dbUser(2L));

        service.delete(2L);
        verify(sysUserMapper).deleteById(2L);

        when(sysUserMapper.updateById(any())).thenReturn(1);
        service.setStatus(2L, 0);
        service.setStatus(2L, 1);
        ArgumentCaptor<SysUser> captor = ArgumentCaptor.forClass(SysUser.class);
        verify(sysUserMapper, org.mockito.Mockito.times(2)).updateById(captor.capture());
        assertEquals(0, captor.getAllValues().get(0).getStatus());
        assertEquals(1, captor.getAllValues().get(1).getStatus());
        assertThrows(BusinessException.class, () -> service.setStatus(2L, 2));
    }

    @Test
    @DisplayName("getById：不存在抛业务异常")
    void getByIdNotFound() {
        when(sysUserMapper.selectById(99L)).thenReturn(null);
        assertThrows(BusinessException.class, () -> service.getById(99L));
    }
}
