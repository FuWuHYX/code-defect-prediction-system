/**
 * 项目模块字典常量（前端展示用，后续如后端提供字典接口可改为动态加载）
 */

/** 仓库平台选项 */
export const PROVIDER_OPTIONS = [
  { value: "GITHUB", label: "GitHub" },
  { value: "GITLAB", label: "GitLab" },
  { value: "GITEE", label: "Gitee" },
  { value: "GIT", label: "Git" },
  { value: "LOCAL", label: "本地仓库" },
];

/** 项目状态选项 */
export const PROJECT_STATUS_OPTIONS = [
  { value: "CREATED", label: "已创建", type: "info" },
  { value: "ANALYZING", label: "分析中", type: "warning" },
  { value: "COMPLETED", label: "已完成", type: "success" },
  { value: "FAILED", label: "失败", type: "danger" },
];

/** 同步状态选项 */
export const SYNC_STATUS_OPTIONS = [
  { value: "NOT_SYNC", label: "未同步", type: "info" },
  { value: "SYNCING", label: "同步中", type: "warning" },
  { value: "SUCCESS", label: "同步成功", type: "success" },
  { value: "FAILED", label: "同步失败", type: "danger" },
];

/** 风险等级选项（本阶段 Commit 尚未分析，列表中为空时展示 -） */
export const RISK_LEVEL_OPTIONS = [
  { value: "HIGH", label: "高风险", type: "danger" },
  { value: "MEDIUM", label: "中风险", type: "warning" },
  { value: "LOW", label: "低风险", type: "success" },
];

/** 开发语言筛选项 */
export const LANGUAGE_OPTIONS = [
  "Java",
  "Python",
  "JavaScript",
  "TypeScript",
  "C",
  "C++",
  "Go",
  "C#",
  "Ruby",
  "PHP",
  "Kotlin",
  "Rust",
  "Other",
];

function pickLabel(options, value) {
  return options.find((item) => item.value === value);
}

export function projectStatusMeta(value) {
  return (
    pickLabel(PROJECT_STATUS_OPTIONS, value) || {
      value,
      label: value || "--",
      type: "info",
    }
  );
}

export function syncStatusMeta(value) {
  return (
    pickLabel(SYNC_STATUS_OPTIONS, value) || {
      value,
      label: value || "--",
      type: "info",
    }
  );
}

export function providerLabel(value) {
  return pickLabel(PROVIDER_OPTIONS, value)?.label || value || "--";
}

export function riskLevelMeta(value) {
  return (
    pickLabel(RISK_LEVEL_OPTIONS, value) || {
      value,
      label: value || "--",
      type: "info",
    }
  );
}

/** 密码长度范围（与后端 PasswordPolicy 保持一致） */
export const PASSWORD_MIN_LENGTH = 8;
export const PASSWORD_MAX_LENGTH = 64;

/** 常见弱密码黑名单（与后端 PasswordPolicy 保持一致，小写比较） */
export const WEAK_PASSWORDS = [
  "123456",
  "12345678",
  "password",
  "admin123",
  "qwerty123",
];

/**
 * 前端密码预校验（后端仍会强制校验）：
 * 长度 8~64，且至少覆盖字母 / 数字 / 特殊符号三类中的两类。
 * @returns {string} 错误提示；通过时返回空字符串
 */
export function checkPassword(value) {
  if (!value) return "请输入密码";
  if (value.length < PASSWORD_MIN_LENGTH || value.length > PASSWORD_MAX_LENGTH) {
    return `密码长度需在 ${PASSWORD_MIN_LENGTH}~${PASSWORD_MAX_LENGTH} 位之间`;
  }
  if (passwordCategoryCount(value) < 2) {
    return "密码需至少包含字母、数字、特殊符号中的两类";
  }
  if (WEAK_PASSWORDS.includes(String(value).toLowerCase())) {
    return "密码过于简单，请更换更复杂的密码";
  }
  return "";
}

/** 统计密码覆盖的字符类型数：字母 / 数字 / 特殊符号（0~3） */
export function passwordCategoryCount(value) {
  const s = String(value ?? "");
  let types = 0;
  if (/[A-Za-z]/.test(s)) types += 1;
  if (/\d/.test(s)) types += 1;
  if (/[^A-Za-z0-9]/.test(s)) types += 1;
  return types;
}

/**
 * 密码强度评估（用于实时强度条）：
 * 0 不达标 / 1 弱 / 2 中 / 3 强；空值为 0。
 * 长度不足或仅 1 类字符为不达标；满足基本要求后按类型数与长度评级。
 */
export function passwordStrength(value) {
  const s = String(value ?? "");
  if (!s) return 0;
  if (s.length < PASSWORD_MIN_LENGTH || passwordCategoryCount(s) < 2) return 1;
  if (WEAK_PASSWORDS.includes(s.toLowerCase())) return 1;
  const types = passwordCategoryCount(s);
  if (types === 3 && s.length >= 10) return 3;
  return 2;
}

/** 中国大陆手机号：1 开头、第二位 3~9、共 11 位数字 */
export function isMobilePhone(value) {
  return /^1[3-9]\d{9}$/.test(String(value ?? "").trim());
}

/** 邮箱格式（与后端 AccountRules.EMAIL 同口径） */
export function isEmail(value) {
  return /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(
    String(value ?? "").trim()
  );
}

/** 注册用户名：5~50 位纯字母（大小写，不含数字与符号，自然不含 @） */
export function isRegisterUsername(value) {
  return /^[A-Za-z]{5,50}$/.test(String(value ?? "").trim());
}

/** SHAP 三态阈值（与后端 fusion_explainer.SHAP_EPSILON 一致） */
export const SHAP_EPSILON = 1e-8;

/**
 * SHAP 贡献方向三态展示口径：
 * RISK 增风险 / SAFE 降风险 / NEUTRAL 中性（|shap| <= epsilon）
 */
export function shapContributionMeta(contribution) {
  if (contribution === "RISK") {
    return { cls: "risk-pos", type: "danger", text: "增风险" };
  }
  if (contribution === "SAFE") {
    return { cls: "risk-neg", type: "success", text: "降风险" };
  }
  return { cls: "risk-neutral", type: "info", text: "中性" };
}

/**
 * 按 SHAP 数值直接判定方向三态（用于仅有数值、无 contribution 字段的场景）。
 */
export function shapDirectionMeta(shapValue) {
  const v = Number(shapValue);
  if (!Number.isFinite(v)) {
    return { cls: "", type: "info", text: "--" };
  }
  if (v > SHAP_EPSILON) {
    return { cls: "risk-pos", type: "danger", text: "增风险" };
  }
  if (v < -SHAP_EPSILON) {
    return { cls: "risk-neg", type: "success", text: "降风险" };
  }
  return { cls: "risk-neutral", type: "info", text: "中性" };
}

/** 性别选项（与后端 SysUser.gender 一致：0 未知 1 男 2 女） */
export const GENDER_OPTIONS = [
  { value: 0, label: "未知", type: "info" },
  { value: 1, label: "男", type: "primary" },
  { value: 2, label: "女", type: "success" },
];

/** 性别展示元信息（非法值兜底为未知） */
export function genderMeta(value) {
  const v = Number(value);
  return (
    GENDER_OPTIONS.find((item) => item.value === v) || {
      value: v,
      label: "未知",
      type: "info",
    }
  );
}

/**
 * 头像首字：未上传头像图片时，用昵称/用户名首字符作为文字头像。
 * ASCII 字母统一大写，中文取第一个字。
 */
export function avatarInitial(name) {
  const s = String(name || "").trim();
  if (!s) return "?";
  return Array.from(s)[0].toUpperCase();
}

/** 无自定义头像时的文字头像底色：同一用户始终得到同一颜色 */
const AVATAR_PALETTE = [
  "#0064FA",
  "#0ea5e9",
  "#10b981",
  "#f59e0b",
  "#f56c6c",
  "#8b5cf6",
  "#14b8a6",
  "#f97316",
];

export function avatarColor(key) {
  const s = String(key ?? "");
  let hash = 0;
  for (let i = 0; i < s.length; i += 1) {
    hash = (hash * 31 + s.charCodeAt(i)) >>> 0;
  }
  return AVATAR_PALETTE[hash % AVATAR_PALETTE.length];
}
