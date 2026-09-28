package com.codedefect.server.security;

import java.util.regex.Pattern;

/**
 * 账号相关格式规则（注册 / 登录 / 个人中心共用同一份口径）。
 *
 * 用户名：5~50 位，仅允许大小写字母，不允许数字与特殊符号（自然不含 @）；
 * 手机号：中国大陆 11 位，1 开头，第二位 3~9；
 * 邮箱  ：常规 local@domain.tld 格式。
 */
public final class AccountRules {

    /** 用户名：5 位以上纯字母（上限与 sys_user.username(50) 对齐） */
    public static final Pattern USERNAME = Pattern.compile("^[A-Za-z]{5,50}$");

    /** 中国大陆手机号 */
    public static final Pattern MOBILE_PHONE = Pattern.compile("^1[3-9]\\d{9}$");

    /** 邮箱（前后端通用的常规口径，完整 RFC 校验交给邮箱可达性本身） */
    public static final Pattern EMAIL =
            Pattern.compile("^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$");

    public enum AccountType { EMAIL, PHONE, USERNAME }

    private AccountRules() {
    }

    public static boolean isUsername(String value) {
        return value != null && USERNAME.matcher(value).matches();
    }

    public static boolean isPhone(String value) {
        return value != null && MOBILE_PHONE.matcher(value).matches();
    }

    public static boolean isEmail(String value) {
        return value != null && EMAIL.matcher(value).matches();
    }

    /**
     * 识别登录 / 注册“账号”输入框的内容类型。
     * 含 @ 一律先按邮箱判定（邮箱不合法会返回 EMAIL，由调用方做格式校验）；
     * 纯 11 位手机号形态按手机号；其余按用户名。
     */
    public static AccountType detect(String account) {
        if (account == null) {
            return AccountType.USERNAME;
        }
        String v = account.trim();
        if (v.contains("@")) {
            return AccountType.EMAIL;
        }
        if (MOBILE_PHONE.matcher(v).matches()) {
            return AccountType.PHONE;
        }
        return AccountType.USERNAME;
    }
}
