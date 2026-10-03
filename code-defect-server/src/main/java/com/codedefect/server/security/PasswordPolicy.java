package com.codedefect.server.security;

import java.util.Locale;
import java.util.Set;

import com.codedefect.server.exception.BusinessException;
import org.springframework.util.StringUtils;

/**
 * 密码强度基础规则（注册 / 修改密码 / 管理员建号共用同一份规则）。
 *
 * 规则保持简单可控，不引入完整密码强度框架：
 * 1. 不允许为空；
 * 2. 长度 8~64；
 * 3. 字符类型至少覆盖「字母 / 数字 / 特殊符号」三类中的两类；
 * 4. 不能命中常见弱密码黑名单（不区分大小写）。
 *
 * 校验失败统一抛 BusinessException，由全局异常处理器返回业务错误码。
 * 存量用户登录不受本规则影响（仅比对哈希），只在设置新密码时强制。
 */
public final class PasswordPolicy {

    public static final int MIN_LENGTH = 8;
    public static final int MAX_LENGTH = 64;

    /** 至少需要覆盖的字符类型数（字母 / 数字 / 特殊符号） */
    public static final int MIN_CATEGORY_TYPES = 2;

    /** 常见弱密码黑名单（小写比较） */
    private static final Set<String> WEAK_PASSWORDS = Set.of(
            "123456",
            "12345678",
            "password",
            "admin123",
            "qwerty123"
    );

    private PasswordPolicy() {
    }

    /**
     * 校验密码是否符合规则。
     *
     * @param rawPassword 明文密码
     * @param fieldLabel  字段中文名（用于错误提示，如“密码”“新密码”）
     */
    public static void validate(String rawPassword, String fieldLabel) {
        if (!StringUtils.hasText(rawPassword)) {
            throw new BusinessException(400, fieldLabel + "不能为空");
        }
        if (rawPassword.length() < MIN_LENGTH || rawPassword.length() > MAX_LENGTH) {
            throw new BusinessException(400,
                    fieldLabel + "长度需在 " + MIN_LENGTH + "~" + MAX_LENGTH + " 位之间");
        }
        if (categoryCount(rawPassword) < MIN_CATEGORY_TYPES) {
            throw new BusinessException(400,
                    fieldLabel + "需至少包含字母、数字、特殊符号中的两类");
        }
        if (WEAK_PASSWORDS.contains(rawPassword.toLowerCase(Locale.ROOT))) {
            throw new BusinessException(400, fieldLabel + "过于简单，请更换更复杂的密码");
        }
    }

    /** 统计密码覆盖的字符类型数：字母 / 数字 / 特殊符号，取值 0~3 */
    public static int categoryCount(CharSequence password) {
        if (password == null) {
            return 0;
        }
        boolean hasLetter = false;
        boolean hasDigit = false;
        boolean hasSymbol = false;
        for (int i = 0; i < password.length(); i++) {
            char c = password.charAt(i);
            if (Character.isLetter(c)) {
                hasLetter = true;
            } else if (Character.isDigit(c)) {
                hasDigit = true;
            } else {
                hasSymbol = true;
            }
        }
        return (hasLetter ? 1 : 0) + (hasDigit ? 1 : 0) + (hasSymbol ? 1 : 0);
    }
}
