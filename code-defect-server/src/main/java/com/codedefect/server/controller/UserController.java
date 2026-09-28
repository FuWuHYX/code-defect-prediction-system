package com.codedefect.server.controller;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.common.Result;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.service.UserService;
import com.codedefect.server.vo.CurrentUserVO;
import com.codedefect.server.vo.ProfileUpdateRequest;
import com.codedefect.server.vo.PasswordChangeRequest;
import com.codedefect.server.vo.UserSaveRequest;
import com.codedefect.server.vo.UserVO;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * 用户管理（/api/users/**，仅 ADMIN）与个人中心（profile / password，登录即可）。
 * CRUD：GET 分页 / GET 详情 / POST 新增 / PUT 编辑 / DELETE 逻辑删除。
 */
@Slf4j
@RestController
@RequestMapping("/api/users")
@RequiredArgsConstructor
public class UserController {

    private final UserService userService;

    /** 头像上传目录：后端工作目录下 uploads/avatars/（WebMvcConfig 映射为 /uploads/**） */
    private static final String AVATAR_DIR = "uploads/avatars";
    private static final long AVATAR_MAX_SIZE = 5 * 1024 * 1024;
    private static final List<String> AVATAR_EXTENSIONS = List.of(".png", ".jpg", ".jpeg", ".gif", ".webp");

    /**
     * 头像上传（任何登录用户）：保存到后端 uploads/avatars/，返回可访问 URL。
     * 仅支持 png/jpg/jpeg/gif/webp，大小不超过 5MB。
     */
    @PostMapping("/avatar")
    public Result<Map<String, String>> uploadAvatar(@RequestParam("file") MultipartFile file) {
        if (file == null || file.isEmpty()) {
            throw new BusinessException("请选择头像图片");
        }
        if (file.getSize() > AVATAR_MAX_SIZE) {
            throw new BusinessException("头像图片不能超过 5MB");
        }
        String original = file.getOriginalFilename();
        String ext = original != null && original.contains(".")
                ? original.substring(original.lastIndexOf(".")).toLowerCase() : "";
        if (!AVATAR_EXTENSIONS.contains(ext)) {
            throw new BusinessException("仅支持 png/jpg/jpeg/gif/webp 格式图片");
        }
        try {
            Path dir = Paths.get(AVATAR_DIR).toAbsolutePath();
            Files.createDirectories(dir);
            String filename = UUID.randomUUID().toString().replace("-", "") + ext;
            file.transferTo(dir.resolve(filename).toFile());
            return Result.success(Map.of("url", "/uploads/avatars/" + filename));
        } catch (IOException e) {
            log.error("头像上传失败", e);
            throw new BusinessException("头像上传失败，请稍后重试");
        }
    }

    /* ---------------- 用户管理（ADMIN） ---------------- */

    @GetMapping
    public Result<PageResult<UserVO>> page(
            @RequestParam(required = false, defaultValue = "1") Long page,
            @RequestParam(required = false, defaultValue = "10") Long size,
            @RequestParam(required = false) String username,
            @RequestParam(required = false) String role,
            @RequestParam(required = false) Integer status) {
        return Result.success(userService.page(page, size, username, role, status));
    }

    @GetMapping("/{id}")
    public Result<UserVO> detail(@PathVariable Long id) {
        return Result.success(userService.getById(id));
    }

    @PostMapping
    public Result<UserVO> create(@Valid @RequestBody UserSaveRequest request) {
        return Result.success(userService.create(request));
    }

    @PutMapping("/{id}")
    public Result<UserVO> update(@PathVariable Long id,
                                 @Valid @RequestBody UserSaveRequest request) {
        return Result.success(userService.update(id, request));
    }

    @DeleteMapping("/{id}")
    public Result<Void> delete(@PathVariable Long id) {
        userService.delete(id);
        return Result.success();
    }

    @PutMapping("/{id}/status")
    public Result<UserVO> setStatus(@PathVariable Long id, @RequestParam Integer status) {
        return Result.success(userService.setStatus(id, status));
    }

    /* ---------------- 个人中心（登录用户） ---------------- */

    @GetMapping("/profile")
    public Result<CurrentUserVO> profile() {
        return Result.success(userService.getProfile(currentUserId()));
    }

    @PutMapping("/profile")
    public Result<CurrentUserVO> updateProfile(@Valid @RequestBody ProfileUpdateRequest request) {
        return Result.success(userService.updateProfile(currentUserId(), request));
    }

    @PutMapping("/password")
    public Result<Void> changePassword(@Valid @RequestBody PasswordChangeRequest request) {
        userService.changePassword(currentUserId(), request);
        return Result.success();
    }

    /**
     * 自助注销账号：逻辑删除（is_deleted=1），不接收任何用户标识，主体一律取自 Token。
     * 注销后 Token 即刻失效（逻辑删除用户无法再通过认证），前端清除登录态。
     */
    @DeleteMapping("/profile")
    public Result<Void> deactivate() {
        userService.deactivateMyself(currentUserId());
        return Result.success();
    }

    private Long currentUserId() {
        return com.codedefect.server.security.SecurityUtils.getCurrentUser().getUserId();
    }
}
