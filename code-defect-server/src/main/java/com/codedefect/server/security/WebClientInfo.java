package com.codedefect.server.security;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.util.StringUtils;

import java.util.List;

/**
 * 登录客户端信息：从 HTTP 请求中提取 IP 与 User-Agent，并离线解析
 * 浏览器 / 操作系统 / 设备类型 / 登录地点。
 *
 * 设计约束：
 * - 不引入第三方 UA 解析依赖，仅做关键字识别（覆盖主流浏览器与系统）；
 * - 不接入外部 GeoIP 服务：地点仅依据 IP 段判定「本机 / 局域网」，公网 IP 返回 null；
 * - IP 优先取反向代理链 X-Forwarded-For 的第一跳。
 */
public record WebClientInfo(String ip,
                            String userAgent,
                            String browser,
                            String os,
                            String deviceType,
                            String location) {

    /** UA 最长留存 500 字符，与 sys_login_log.user_agent 字段长度一致 */
    private static final int UA_MAX_LENGTH = 500;
    private static final String UNKNOWN = "未知";

    public static WebClientInfo from(HttpServletRequest request) {
        if (request == null) {
            return new WebClientInfo(null, null, UNKNOWN, UNKNOWN, "PC", null);
        }
        String ip = resolveIp(request);
        String ua = trim(request.getHeader("User-Agent"));
        String normalizedUa = ua == null ? "" : ua;
        return new WebClientInfo(
                ip,
                ua,
                resolveBrowser(normalizedUa),
                resolveOs(normalizedUa),
                resolveDeviceType(normalizedUa),
                resolveLocation(ip));
    }

    /** 提取真实客户端 IP：代理链头优先，过滤 unknown 与本机 IPv6 形态 */
    private static String resolveIp(HttpServletRequest request) {
        String ip = firstProxyHop(request.getHeader("X-Forwarded-For"));
        if (!StringUtils.hasText(ip)) {
            ip = pickHeader(request,
                    "X-Real-IP",
                    "Proxy-Client-IP",
                    "WL-Proxy-Client-IP",
                    "HTTP_CLIENT_IP",
                    "HTTP_X_FORWARDED_FOR");
        }
        if (!StringUtils.hasText(ip) || "unknown".equalsIgnoreCase(ip)) {
            ip = request.getRemoteAddr();
        }
        if ("0:0:0:0:0:0:0:1".equals(ip)) {
            ip = "127.0.0.1";
        }
        return StringUtils.hasText(ip) && ip.length() <= 50 ? ip.trim() : null;
    }

    /** X-Forwarded-For: client, proxy1, proxy2 —— 取第一跳 */
    private static String firstProxyHop(String xff) {
        if (!StringUtils.hasText(xff)) {
            return null;
        }
        for (String part : List.of(xff.split(","))) {
            String candidate = part == null ? "" : part.trim();
            if (!candidate.isEmpty() && !"unknown".equalsIgnoreCase(candidate)) {
                return candidate;
            }
        }
        return null;
    }

    private static String pickHeader(HttpServletRequest request, String... names) {
        for (String name : names) {
            String value = request.getHeader(name);
            if (StringUtils.hasText(value) && !"unknown".equalsIgnoreCase(value)) {
                return value.trim();
            }
        }
        return null;
    }

    /** 浏览器识别：Edge / Opera 必须先于 Chrome / Safari 判断（UA 存在包含关系） */
    private static String resolveBrowser(String ua) {
        if (ua.isEmpty()) {
            return UNKNOWN;
        }
        if (ua.contains("Edg/") || ua.contains("Edge/") || ua.contains("Edg AOSP") || ua.contains("EdgiOS")) {
            return "Edge";
        }
        if (ua.contains("OPR/") || ua.contains("Opera/") || ua.contains("Opera Mini")) {
            return "Opera";
        }
        if (ua.contains("MicroMessenger/")) {
            return "微信浏览器";
        }
        if (ua.contains("Firefox/") || ua.contains("FxiOS/")) {
            return "Firefox";
        }
        if (ua.contains("Chrome/") && !ua.contains("Chromium")) {
            return "Chrome";
        }
        if (ua.contains("Chrome/")) {
            return "Chromium";
        }
        if (ua.contains("Trident/") || ua.contains("MSIE")) {
            return "IE";
        }
        if (ua.contains("Safari/") && ua.contains("Version/")) {
            return "Safari";
        }
        return UNKNOWN;
    }

    private static String resolveOs(String ua) {
        if (ua.isEmpty()) {
            return UNKNOWN;
        }
        if (ua.contains("Windows")) {
            return "Windows";
        }
        if (ua.contains("Android")) {
            return "Android";
        }
        if (ua.contains("iPhone") || ua.contains("iPod")) {
            return "iOS";
        }
        if (ua.contains("iPad")) {
            return "iPadOS";
        }
        if (ua.contains("Mac OS X")) {
            return "macOS";
        }
        if (ua.contains("HarmonyOS") || ua.contains("OpenHarmony")) {
            return "HarmonyOS";
        }
        if (ua.contains("Linux") || ua.contains("X11")) {
            return "Linux";
        }
        return UNKNOWN;
    }

    private static String resolveDeviceType(String ua) {
        if (ua.contains("iPad") || (ua.contains("Android") && !ua.contains("Mobile"))) {
            return "TABLET";
        }
        if (ua.contains("Mobile")
                || ua.contains("iPhone")
                || ua.contains("iPod")
                || ua.contains("Android")
                || ua.contains("Windows Phone")) {
            return "MOBILE";
        }
        return "PC";
    }

    /** 地点离线判定：回环 → 本机；私网 / 链路本地段 → 局域网；其余（公网）不臆造，返回 null */
    private static String resolveLocation(String ip) {
        if (!StringUtils.hasText(ip)) {
            return null;
        }
        if ("127.0.0.1".equals(ip) || "localhost".equalsIgnoreCase(ip) || "::1".equals(ip)) {
            return "本机";
        }
        if (ip.startsWith("10.")
                || ip.startsWith("192.168.")
                || ip.startsWith("169.254.")
                || isPrivate172(ip)) {
            return "局域网";
        }
        return null;
    }

    /** 172.16.0.0 ~ 172.31.255.255 私网段 */
    private static boolean isPrivate172(String ip) {
        if (!ip.startsWith("172.")) {
            return false;
        }
        String[] segments = ip.split("\\.");
        if (segments.length < 2) {
            return false;
        }
        try {
            int second = Integer.parseInt(segments[1]);
            return second >= 16 && second <= 31;
        } catch (NumberFormatException e) {
            return false;
        }
    }

    private static String trim(String value) {
        if (!StringUtils.hasText(value)) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.length() > UA_MAX_LENGTH ? trimmed.substring(0, UA_MAX_LENGTH) : trimmed;
    }
}
