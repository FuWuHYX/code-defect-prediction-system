-- =========================================================
-- 数据库：code_defect_prediction_db
-- 项目：《基于代码特征与大语言模型融合的代码变更缺陷预测及可解释分析系统设计与实现》
-- MySQL 8.x
-- =========================================================

-- ###########################################################################
-- # !! 安全保险：防止「全选直接执行」误删整库
-- # -----------------------------------------------------------------------
-- # 本脚本含 DROP DATABASE / DROP TABLE 等破坏性语句，受总开关保护：
-- #
-- #   @confirm_rebuild = 0（默认，安全模式）
-- #     * 跳过 DROP DATABASE、跳过全部 DROP TABLE（语句被替换成提示 SELECT）
-- #     * CREATE DATABASE / CREATE TABLE 均为 IF NOT EXISTS，已存在不重建
-- #     * 初始化数据使用 INSERT IGNORE，已存在不覆盖
-- #     => 安全模式下即使全选执行，也【不会改动任何现有数据】，
-- #        仅末尾的只读检查 SELECT 正常出结果
-- #
-- #   @confirm_rebuild = 1（重建模式，会清空全部数据！）
-- #     确实要从零重建时：把下面【第 1 步】的 0 改成 1，再全选执行。
-- #     注意开关是会话变量，必须在同一个查询窗口/同一会话内连续执行。
-- ###########################################################################

-- 【第 1 步：安全总开关】需要重建时手动改为 1，平时务必保持 0
SET @confirm_rebuild := 0;

-- 【第 2 步】DROP DATABASE：仅当开关 = 1 才真正执行，否则替换为提示 SELECT
SET @_guard_sql := IF(@confirm_rebuild = 1,
    'DROP DATABASE code_defect_prediction_db',
    'SELECT ''[安全保险] @confirm_rebuild<>1，已跳过 DROP DATABASE，现有数据库完好'' AS 安全提示');
PREPARE _guard_stmt FROM @_guard_sql;
EXECUTE _guard_stmt;
DEALLOCATE PREPARE _guard_stmt;

-- 安全模式下库已存在不报错；重建模式下库刚被删除，此处重新创建
CREATE DATABASE IF NOT EXISTS code_defect_prediction_db
    DEFAULT CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE code_defect_prediction_db;

SET FOREIGN_KEY_CHECKS = 0;

-- 【第 3 步】11 张业务表的 DROP TABLE 同样受总开关保护
-- （已关闭外键检查，删除顺序无关；external_dataset_sample 不在本脚本，不受影响）
SET @_guard_sql := IF(@confirm_rebuild = 1,
    'DROP TABLE IF EXISTS shap_result, szz_review_decision, sys_operation_log, analysis_task, prediction_result, model_info, feature_data, commit_file, commit_info, project, sys_user',
    'SELECT ''[安全保险] @confirm_rebuild<>1，已跳过全部 DROP TABLE，现有表结构与数据完好'' AS 安全提示');
PREPARE _guard_stmt FROM @_guard_sql;
EXECUTE _guard_stmt;
DEALLOCATE PREPARE _guard_stmt;

-- =========================================================
-- 1. 系统用户表 sys_user
-- =========================================================
CREATE TABLE IF NOT EXISTS sys_user (
    id              BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '用户ID',
    username        VARCHAR(50)  NOT NULL COMMENT '用户名',
    password_hash   VARCHAR(255) NOT NULL COMMENT '密码哈希',
    nickname        VARCHAR(100) DEFAULT NULL COMMENT '用户昵称',
    email           VARCHAR(100) DEFAULT NULL COMMENT '邮箱',
    phone           VARCHAR(20)  DEFAULT NULL COMMENT '手机号',
    avatar          VARCHAR(500) DEFAULT NULL COMMENT '头像URL：外链或后端上传',
    gender          TINYINT      NOT NULL DEFAULT 0 COMMENT '性别：0未知 1男 2女',
    role            VARCHAR(30)  NOT NULL DEFAULT 'USER' COMMENT '角色：ADMIN/USER',
    status          TINYINT      NOT NULL DEFAULT 1 COMMENT '用户状态：1启用 0禁用',
    last_login_time DATETIME     DEFAULT NULL COMMENT '最后登录时间',
    last_login_ip   VARCHAR(50)  DEFAULT NULL COMMENT '最后登录IP',
    login_count     INT          NOT NULL DEFAULT 0 COMMENT '累计登录成功次数',
    is_deleted      TINYINT      NOT NULL DEFAULT 0 COMMENT '是否删除：0否 1是',
    create_time     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    update_time     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    UNIQUE KEY uk_sys_user_username (username),
    UNIQUE KEY uk_sys_user_email (email),
    UNIQUE KEY uk_sys_user_phone (phone),
    KEY idx_sys_user_status (status),
    KEY idx_sys_user_deleted (is_deleted)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='系统用户表';

-- =========================================================
-- 2. 项目表 project
-- =========================================================
CREATE TABLE IF NOT EXISTS project (
    id                  BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '项目ID',
    project_name        VARCHAR(150) NOT NULL COMMENT '项目名称',
    project_key         VARCHAR(100) NOT NULL COMMENT '项目唯一标识',
    description         VARCHAR(1000) DEFAULT NULL COMMENT '项目描述',
    language            VARCHAR(50)  DEFAULT NULL COMMENT '主要开发语言',
    repository_url      VARCHAR(500) NOT NULL COMMENT 'Git仓库地址',
    repository_provider VARCHAR(30)  NOT NULL DEFAULT 'GIT' COMMENT '仓库平台：GITHUB/GITLAB/GITEE/GIT/LOCAL',
    default_branch      VARCHAR(100) NOT NULL DEFAULT 'main' COMMENT '默认分析分支',
    local_path          VARCHAR(500) DEFAULT NULL COMMENT '服务器本地仓库路径',
    last_sync_hash      VARCHAR(64)  DEFAULT NULL COMMENT '最近同步Commit Hash',
    last_sync_time      DATETIME     DEFAULT NULL COMMENT '最近同步时间',
    sync_status         VARCHAR(30)  NOT NULL DEFAULT 'NOT_SYNC' COMMENT '同步状态：NOT_SYNC/SYNCING/SUCCESS/FAILED',
    status              VARCHAR(30)  NOT NULL DEFAULT 'CREATED' COMMENT '项目状态：CREATED/ANALYZING/COMPLETED/FAILED',
    created_by          BIGINT       DEFAULT NULL COMMENT '创建用户ID',
    is_deleted          TINYINT      NOT NULL DEFAULT 0 COMMENT '是否删除：0否 1是',
    create_time         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    update_time         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    CONSTRAINT fk_project_user
        FOREIGN KEY (created_by) REFERENCES sys_user(id)
        ON DELETE SET NULL ON UPDATE CASCADE,

    UNIQUE KEY uk_project_key (project_key),
    INDEX idx_project_status (status),
    INDEX idx_project_created_by (created_by),
    INDEX idx_project_sync_status (sync_status),
    INDEX idx_project_is_deleted (is_deleted)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='代码项目表';

-- =========================================================
-- 3. Commit提交信息表 commit_info
-- =========================================================
CREATE TABLE IF NOT EXISTS commit_info (
    id              BIGINT       NOT NULL AUTO_INCREMENT COMMENT 'Commit记录ID',
    project_id      BIGINT       NOT NULL COMMENT '所属项目ID',
    commit_hash     VARCHAR(64)  NOT NULL COMMENT '完整Commit Hash',
    short_hash      VARCHAR(16)  DEFAULT NULL COMMENT '短Commit Hash',
    parent_hash     VARCHAR(64)  DEFAULT NULL COMMENT '父Commit Hash',
    author_name     VARCHAR(150) DEFAULT NULL COMMENT '代码作者',
    author_email    VARCHAR(150) DEFAULT NULL COMMENT '作者邮箱',
    committer_name  VARCHAR(150) DEFAULT NULL COMMENT '提交者名称',
    commit_message  MEDIUMTEXT   COMMENT 'Commit提交信息',
    commit_time     DATETIME     NOT NULL COMMENT 'Commit提交时间',
    added_lines     INT          NOT NULL DEFAULT 0 COMMENT '新增代码行数',
    deleted_lines   INT          NOT NULL DEFAULT 0 COMMENT '删除代码行数',
    changed_files   INT          NOT NULL DEFAULT 0 COMMENT '修改文件数量',
    defect_label    TINYINT      DEFAULT NULL COMMENT '真实缺陷标签：1缺陷 0正常 NULL未知',
    label_source    VARCHAR(50)  DEFAULT NULL COMMENT '标签来源：DATASET/SZZ/MANUAL',
    risk_level      VARCHAR(20)  DEFAULT NULL COMMENT '风险等级：LOW/MEDIUM/HIGH',
    analyzed        TINYINT      NOT NULL DEFAULT 0 COMMENT '是否已完成分析：1是 0否',
    is_deleted      TINYINT      NOT NULL DEFAULT 0 COMMENT '是否删除：0否 1是',
    create_time     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    update_time     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    PRIMARY KEY (id),
    CONSTRAINT fk_commit_project
        FOREIGN KEY (project_id) REFERENCES project(id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    UNIQUE KEY uk_project_commit_hash (project_id, commit_hash),
    INDEX idx_commit_project_time (project_id, commit_time),
    INDEX idx_commit_time (commit_time),
    INDEX idx_commit_author (author_name),
    INDEX idx_commit_risk (risk_level),
    INDEX idx_commit_analyzed (analyzed),
    INDEX idx_commit_defect_label (defect_label),
    INDEX idx_commit_is_deleted (is_deleted)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='Git Commit提交信息表';

-- =========================================================
-- 4. Commit修改文件表 commit_file
-- =========================================================
CREATE TABLE IF NOT EXISTS commit_file (
    id              BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '修改文件记录ID',
    commit_id       BIGINT        NOT NULL COMMENT '所属Commit ID',
    old_file_path   VARCHAR(1000) DEFAULT NULL COMMENT '修改前文件路径',
    new_file_path   VARCHAR(1000) DEFAULT NULL COMMENT '修改后文件路径',
    file_name       VARCHAR(255)  DEFAULT NULL COMMENT '文件名称',
    file_extension  VARCHAR(50)   DEFAULT NULL COMMENT '文件扩展名',
    change_type     VARCHAR(20)   NOT NULL DEFAULT 'MODIFY' COMMENT '修改类型：ADD/MODIFY/DELETE/RENAME',
    added_lines     INT           NOT NULL DEFAULT 0 COMMENT '该文件新增代码行数',
    deleted_lines   INT           NOT NULL DEFAULT 0 COMMENT '该文件删除代码行数',
    old_content     LONGTEXT      COMMENT '修改前完整代码（建议仅中小规模使用）',
    new_content     LONGTEXT      COMMENT '修改后完整代码（建议仅中小规模使用）',
    diff_text       LONGTEXT      COMMENT 'Git Diff内容',
    create_time     DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',

    CONSTRAINT fk_commit_file_commit
        FOREIGN KEY (commit_id) REFERENCES commit_info(id)
        ON DELETE CASCADE ON UPDATE CASCADE,

    INDEX idx_commit_file_commit (commit_id),
    INDEX idx_commit_file_name (file_name),
    INDEX idx_commit_file_type (change_type)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='Commit修改文件明细表';

-- =========================================================
-- 5. Commit代码特征表 feature_data
-- =========================================================
CREATE TABLE IF NOT EXISTS feature_data (
    id              BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '特征记录ID',
    commit_id       BIGINT       NOT NULL COMMENT '所属Commit ID',

    -- 修改规模特征
    la              DOUBLE       NOT NULL DEFAULT 0 COMMENT 'Lines Added 新增行数',
    ld              DOUBLE       NOT NULL DEFAULT 0 COMMENT 'Lines Deleted 删除行数',
    lt              DOUBLE       NOT NULL DEFAULT 0 COMMENT 'Lines of Code 修改前代码规模',

    -- 修改范围特征
    nf              INT          NOT NULL DEFAULT 0 COMMENT '修改文件数量',
    nd              INT          NOT NULL DEFAULT 0 COMMENT '修改目录数量',
    ns              INT          NOT NULL DEFAULT 0 COMMENT '修改子系统数量',
    entropy         DOUBLE       NOT NULL DEFAULT 0 COMMENT '修改分布熵',

    -- 历史特征
    nuc             INT          NOT NULL DEFAULT 0 COMMENT '相关文件历史修改次数',
    age             DOUBLE       NOT NULL DEFAULT 0 COMMENT '距离最近一次修改的时间',
    ndev            INT          NOT NULL DEFAULT 0 COMMENT '历史修改开发者数量',

    -- 开发者经验特征
    exp             DOUBLE       NOT NULL DEFAULT 0 COMMENT '开发者总体经验',
    rexp            DOUBLE       NOT NULL DEFAULT 0 COMMENT '开发者近期经验',
    sexp            DOUBLE       NOT NULL DEFAULT 0 COMMENT '开发者子系统经验',

    -- 复杂度特征
    complexity      DOUBLE       NOT NULL DEFAULT 0 COMMENT '代码复杂度',
    method_count    INT          NOT NULL DEFAULT 0 COMMENT '修改方法数量',

    extra_features  JSON         DEFAULT NULL COMMENT '扩展特征JSON',
    feature_version VARCHAR(30)  NOT NULL DEFAULT 'v1' COMMENT '特征提取版本',
    create_time     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    update_time     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    CONSTRAINT fk_feature_commit
        FOREIGN KEY (commit_id) REFERENCES commit_info(id)
        ON DELETE CASCADE ON UPDATE CASCADE,

    UNIQUE KEY uk_feature_commit_version (commit_id, feature_version)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='Commit传统代码特征表';

-- =========================================================
-- 6. 模型信息表 model_info
-- =========================================================
CREATE TABLE IF NOT EXISTS model_info (
    id              BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '模型ID',
    model_name      VARCHAR(150) NOT NULL COMMENT '模型显示名称',
    model_code      VARCHAR(100) NOT NULL COMMENT '模型唯一标识',
    model_type      VARCHAR(50)  NOT NULL COMMENT '模型类型：BASELINE/SEMANTIC/FUSION',
    model_version   VARCHAR(50)  NOT NULL COMMENT '模型版本',
    framework       VARCHAR(100) DEFAULT NULL COMMENT '模型框架',
    file_path       VARCHAR(500) DEFAULT NULL COMMENT '模型文件保存路径',

    -- 训练相关信息
    train_dataset   VARCHAR(200) DEFAULT NULL COMMENT '训练数据集名称',
    train_samples   INT          DEFAULT NULL COMMENT '训练样本数量',
    train_time      DATETIME     DEFAULT NULL COMMENT '模型训练完成时间',

    precision_score DECIMAL(10,6) DEFAULT NULL COMMENT 'Precision指标',
    recall_score    DECIMAL(10,6) DEFAULT NULL COMMENT 'Recall指标',
    f1_score        DECIMAL(10,6) DEFAULT NULL COMMENT 'F1指标',
    roc_auc         DECIMAL(10,6) DEFAULT NULL COMMENT 'ROC-AUC指标',
    pr_auc          DECIMAL(10,6) DEFAULT NULL COMMENT 'PR-AUC指标',
    is_default      TINYINT      NOT NULL DEFAULT 0 COMMENT '是否为系统默认模型：1是 0否',
    status          TINYINT      NOT NULL DEFAULT 1 COMMENT '模型状态：1启用 0禁用',
    description     VARCHAR(1000) DEFAULT NULL COMMENT '模型说明',
    create_time     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    update_time     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    UNIQUE KEY uk_model_code_version (model_code, model_version)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='AI预测模型信息表';

-- =========================================================
-- 7. 缺陷预测结果表 prediction_result
-- =========================================================
CREATE TABLE IF NOT EXISTS prediction_result (
    id                  BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '预测结果ID',
    commit_id           BIGINT       NOT NULL COMMENT '所属Commit ID',
    model_id            BIGINT       NOT NULL COMMENT '预测模型ID',
    prediction_label    TINYINT      DEFAULT NULL COMMENT '预测标签：1缺陷 0正常（FAILED 时为 NULL）',
    defect_probability  DECIMAL(10,6) DEFAULT NULL COMMENT '缺陷概率0~1（FAILED 时为 NULL）',
    normal_probability  DECIMAL(10,6) DEFAULT NULL COMMENT '正常概率0~1（FAILED 时为 NULL）',
    risk_level          VARCHAR(20)  DEFAULT NULL COMMENT '风险等级：LOW/MEDIUM/HIGH（FAILED 时为 NULL）',
    threshold_value     DECIMAL(10,6) NOT NULL DEFAULT 0.500000 COMMENT '分类阈值',
    inference_time_ms   INT          DEFAULT NULL COMMENT '模型推理耗时ms',
    prediction_status   VARCHAR(20)  NOT NULL DEFAULT 'SUCCESS' COMMENT '预测状态：SUCCESS/FAILED',
    error_message       TEXT         DEFAULT NULL COMMENT '预测失败原因',

    -- LLM解释结果
    llm_provider        VARCHAR(100) DEFAULT NULL COMMENT '大语言模型提供方',
    llm_model           VARCHAR(100) DEFAULT NULL COMMENT '大语言模型名称',
    change_summary      TEXT         COMMENT '代码修改概述',
    risk_reason         LONGTEXT     COMMENT '风险原因分析',
    defect_type         VARCHAR(500) DEFAULT NULL COMMENT '可能存在的缺陷类型',
    risk_code           LONGTEXT     COMMENT '重点风险代码',
    modify_suggestion   LONGTEXT     COMMENT '代码修改建议',
    test_suggestion     LONGTEXT     COMMENT '测试建议',
    llm_raw_response    LONGTEXT     COMMENT 'LLM原始返回内容',
    explanation_status  VARCHAR(20)  NOT NULL DEFAULT 'NOT_GENERATED' COMMENT '解释状态：NOT_GENERATED/SUCCESS/FAILED',
    explanation_error   TEXT         DEFAULT NULL COMMENT '解释失败原因',

    create_time         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    update_time         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    CONSTRAINT fk_prediction_commit
        FOREIGN KEY (commit_id) REFERENCES commit_info(id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_prediction_model
        FOREIGN KEY (model_id) REFERENCES model_info(id)
        ON DELETE RESTRICT ON UPDATE CASCADE,

    UNIQUE KEY uk_commit_model (commit_id, model_id),

    -- 概率范围约束
    CONSTRAINT chk_defect_probability CHECK (defect_probability IS NULL OR (defect_probability >= 0 AND defect_probability <= 1)),
    CONSTRAINT chk_normal_probability CHECK (normal_probability IS NULL OR (normal_probability >= 0 AND normal_probability <= 1)),
    CONSTRAINT chk_threshold_value CHECK (threshold_value >= 0 AND threshold_value <= 1),

    INDEX idx_prediction_commit (commit_id),
    INDEX idx_prediction_model (model_id),
    INDEX idx_prediction_risk (risk_level),
    INDEX idx_prediction_status (prediction_status),
    INDEX idx_prediction_time (create_time)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='代码缺陷预测及LLM解释结果表';

-- =========================================================
-- 8. SHAP模型解释结果表 shap_result
-- =========================================================
CREATE TABLE IF NOT EXISTS shap_result (
    id                   BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT 'SHAP记录ID',
    prediction_id        BIGINT       NOT NULL COMMENT '预测结果ID',
    feature_name         VARCHAR(150) NOT NULL COMMENT '特征名称',
    feature_display_name VARCHAR(150) DEFAULT NULL COMMENT '前端显示名称',
    feature_value        VARCHAR(500) DEFAULT NULL COMMENT '原始特征值',
    shap_value           DOUBLE       NOT NULL COMMENT 'SHAP贡献值',
    contribution         VARCHAR(20)  DEFAULT NULL COMMENT '影响方向：RISK/SAFE',
    rank_no              INT          DEFAULT NULL COMMENT '贡献度排名',
    create_time          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',

    CONSTRAINT fk_shap_prediction
        FOREIGN KEY (prediction_id) REFERENCES prediction_result(id)
        ON DELETE CASCADE ON UPDATE CASCADE,

    INDEX idx_shap_prediction (prediction_id),
    INDEX idx_shap_rank (rank_no),
    INDEX idx_shap_feature_name (feature_name)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='SHAP模型可解释分析结果表';

-- =========================================================
-- 9. 项目分析任务表 analysis_task
-- =========================================================
CREATE TABLE IF NOT EXISTS analysis_task (
    id                  BIGINT PRIMARY KEY AUTO_INCREMENT COMMENT '分析任务ID',
    project_id          BIGINT       NOT NULL COMMENT '所属项目ID',
    created_by          BIGINT       DEFAULT NULL COMMENT '创建用户ID',
    task_no             VARCHAR(64)  DEFAULT NULL COMMENT '任务编号（业务可见）',
    task_type           VARCHAR(30)  NOT NULL DEFAULT 'FULL_ANALYSIS' COMMENT '任务类型：SYNC/FULL_ANALYSIS/PREDICT',
    task_status         VARCHAR(30)  NOT NULL DEFAULT 'PENDING' COMMENT '任务状态：PENDING/RUNNING/SUCCESS/FAILED/CANCELED',
    progress            INT          NOT NULL DEFAULT 0 COMMENT '任务进度0~100',
    total_commits       INT          NOT NULL DEFAULT 0 COMMENT 'Commit总数量',
    processed_commits   INT          NOT NULL DEFAULT 0 COMMENT '已经处理的Commit数量',
    success_commits     INT          NOT NULL DEFAULT 0 COMMENT '处理成功Commit数量',
    failed_commits      INT          NOT NULL DEFAULT 0 COMMENT '处理失败Commit数量',
    current_stage       VARCHAR(100) DEFAULT NULL COMMENT '当前任务阶段',
    error_message       TEXT         DEFAULT NULL COMMENT '任务失败原因',
    start_time          DATETIME     DEFAULT NULL COMMENT '任务开始时间',
    end_time            DATETIME     DEFAULT NULL COMMENT '任务结束时间',
    create_time         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    update_time         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    CONSTRAINT fk_analysis_task_project
        FOREIGN KEY (project_id) REFERENCES project(id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_analysis_task_user
        FOREIGN KEY (created_by) REFERENCES sys_user(id)
        ON DELETE SET NULL ON UPDATE CASCADE,

    CONSTRAINT chk_progress CHECK (progress >= 0 AND progress <= 100),

    UNIQUE KEY uk_task_no (task_no),
    INDEX idx_analysis_project (project_id),
    INDEX idx_analysis_status (task_status),
    INDEX idx_analysis_create_time (create_time),
    INDEX idx_analysis_created_by (created_by),
    INDEX idx_analysis_task_no (task_no)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='项目代码分析任务表';

-- =========================================================
-- 10. 操作审计日志表 sys_operation_log
-- =========================================================
CREATE TABLE IF NOT EXISTS sys_operation_log (
    id                  BIGINT       PRIMARY KEY AUTO_INCREMENT COMMENT '日志ID',
    user_id             BIGINT       DEFAULT NULL COMMENT '操作人ID（匿名接口如登录失败时为空）',
    username            VARCHAR(50)  DEFAULT NULL COMMENT '操作人用户名快照',
    operation           VARCHAR(50)  NOT NULL COMMENT '操作类型：REGISTER/LOGIN/LOGOUT/PREDICT/LLM_EXPLAIN/PROJECT_SYNC/COMMIT_PARSE/MODEL_TRAIN/MODEL_COMPARE/SEMANTIC_TRAIN/MANUAL_SCAN/AUTO_SCAN',
    module              VARCHAR(50)  DEFAULT NULL COMMENT '业务模块：AUTH/PROJECT/COMMIT/PREDICTION/MODEL/SCAN',
    project_id          BIGINT       DEFAULT NULL COMMENT '关联项目ID（适用时）',
    biz_id              VARCHAR(64)  DEFAULT NULL COMMENT '关联业务ID（commitId/taskId/modelId 等）',
    request_method      VARCHAR(10)  DEFAULT NULL COMMENT 'HTTP 请求方法',
    request_uri         VARCHAR(255) DEFAULT NULL COMMENT '请求 URI',
    request_params      TEXT         DEFAULT NULL COMMENT '请求参数（JSON，已脱敏并截断）',
    result_status       VARCHAR(10)  NOT NULL DEFAULT 'SUCCESS' COMMENT '操作结果：SUCCESS/FAIL',
    error_msg           TEXT         DEFAULT NULL COMMENT '失败原因（截断存储）',
    ip                  VARCHAR(50)  DEFAULT NULL COMMENT '操作 IP（兼容 IPv6）',
    user_agent          VARCHAR(500) DEFAULT NULL COMMENT '客户端 User-Agent',
    cost_ms             BIGINT       DEFAULT NULL COMMENT '接口耗时（毫秒）',
    operation_time      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '操作发生时间',

    INDEX idx_oplog_username   (username),
    INDEX idx_oplog_operation  (operation),
    INDEX idx_oplog_project_id (project_id),
    INDEX idx_oplog_time       (operation_time)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='操作审计日志表';

-- =========================================================
-- 11. SZZ 审核决策表 szz_review_decision
-- 替代引擎本地 review_decisions.json，避免引擎目录清理/迁移丢审核进度
-- =========================================================
CREATE TABLE IF NOT EXISTS szz_review_decision (
    id           BIGINT       PRIMARY KEY AUTO_INCREMENT COMMENT '决策ID',
    project_id   BIGINT       NOT NULL COMMENT '所属项目ID',
    commit_id    BIGINT       NOT NULL COMMENT '候选 inducing commit 的 commit_info.id',
    decision     VARCHAR(16)  NOT NULL COMMENT '审核决策：ACCEPT/REJECT',
    note         VARCHAR(500) DEFAULT NULL COMMENT '审核备注',
    commit_hash  VARCHAR(64)  DEFAULT NULL COMMENT 'inducing commit hash 快照',
    updated_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
                 ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',

    UNIQUE KEY uk_szz_decision (project_id, commit_id),
    INDEX idx_szz_decision_project (project_id)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_unicode_ci
  COMMENT='SZZ 审核决策表';

-- =========================================================
-- 初始化 Final Fusion 模型（与 Engine models/ 目录下已训练产物对应）
-- 在线预测 / Dashboard 仅识别 FINAL_FUSION_LR / FINAL_FUSION_XGBOOST；
-- file_path 为相对于 Engine 工作目录的路径，必须与实际模型文件一致。
-- 指标取自模型 meta.json 的留出测试集（test）结果。
-- =========================================================
-- INSERT IGNORE：安全模式重复执行时，已存在的同 (model_code, model_version) 行会被跳过
INSERT IGNORE INTO model_info (
    model_name, model_code, model_type, model_version,
    framework, file_path, train_samples, train_time,
    precision_score, recall_score, f1_score, roc_auc, pr_auc,
    is_default, status, description
) VALUES
(
    'Final Fusion-LR',
    'FINAL_FUSION_LR',
    'FUSION',
    'v1',
    'scikit-learn',
    'models/final-fusion-lr_v1.joblib',
    44,
    '2026-09-26 19:05:26',
    0.500000, 0.333333, 0.400000, 0.619048, 0.655556,
    1,
    1,
    'JIT(15维) + CodeBERT CLS(768维) = 783维 Final Fusion 逻辑回归模型（StandardScaler + class_weight=balanced，系统默认激活模型，可在模型管理页切换）'
),
(
    'Final Fusion-XGBoost',
    'FINAL_FUSION_XGBOOST',
    'FUSION',
    'v1',
    'XGBoost',
    'models/final-fusion-xgboost_v1.json',
    44,
    '2026-09-26 19:05:27',
    0.000000, 0.000000, 0.000000, 0.238095, 0.261905,
    0,
    1,
    'JIT(15维) + CodeBERT CLS(768维) = 783维 Final Fusion XGBoost 模型（支持 TreeSHAP，可在模型管理页激活切换）'
);

-- =========================================================
-- 初始化用户（密码:123456）
-- =========================================================
-- INSERT IGNORE：安全模式重复执行时，已存在的 admin/testuser 行会被跳过，绝不覆盖
INSERT IGNORE INTO sys_user (
    id, username, password_hash, nickname, email, phone, avatar, gender,
    role, status, last_login_time, is_deleted, create_time, update_time
) VALUES
(
    1, 'admin',
    '$2a$10$vUhM5vR9zt9Bw7tlERvdcuJ27kioF3/KqL6Y6RnSy5B.dB5MANXC.',
    '系统管理员',
    'admin@example.com',
    '13800000000',
    'https://tse1.mm.bing.net/th/id/OIP.CtkZJG8iFPtQUSLFXfNzlAHaGx?r=0&rs=1&pid=ImgDetMain&o=7&rm=3',
    1,
    'ADMIN',
    1,
    '2026-10-03 08:16:07',
    0,
    '2026-09-26 22:40:19',
    '2026-10-03 08:54:37'
),
(
    2, 'testuser',
    '$2a$10$Mykhezz6gkgxeRu76HtpeOAIVGoGrDF1x3cA0Kaq.dbpQ8TUoEFE.',
    '测试用户',
    'testuser@example.com',
    '13800000001',
    'https://imgs.qiubiaoqing.com/qiubiaoqing/user_pre_up_imgs/682f249d9830eSan.jpg',
    0,
    'USER',
    1,
    NULL,
    0,
    '2026-09-26 22:46:20',
    '2026-10-03 08:55:28'
);


-- =========================================================
-- 检查
-- =========================================================
USE code_defect_prediction_db;
SELECT DATABASE();
SHOW TABLES;

-- 查看所有表信息
SELECT TABLE_NAME,ENGINE,TABLE_COMMENT,TABLE_ROWS 
FROM INFORMATION_SCHEMA.TABLES 
WHERE TABLE_SCHEMA='code_defect_prediction_db';

-- =========================================================
-- 项目样本展示
-- =========================================================
USE code_defect_prediction_db;

SELECT 
    p.id,
    p.project_name,
    p.project_key,
    p.language,
    COUNT(c.id) AS commits,
    SUM(CASE WHEN c.defect_label = 1 THEN 1 ELSE 0 END) AS 正样本,
    SUM(CASE WHEN c.defect_label = 0 THEN 1 ELSE 0 END) AS 负样本,
    SUM(CASE WHEN c.defect_label IS NULL THEN 1 ELSE 0 END) AS 未标注
FROM project p
LEFT JOIN commit_info c ON c.project_id = p.id AND c.is_deleted = 0
WHERE p.is_deleted = 0
GROUP BY p.id, p.project_name, p.project_key, p.language
ORDER BY commits DESC, p.project_name;

SELECT 
    (SELECT COUNT(*) FROM project WHERE is_deleted = 0) AS 项目总数,
    (SELECT COUNT(*) FROM commit_info WHERE is_deleted = 0) AS commits总数,
    (SELECT COUNT(*) FROM commit_info WHERE defect_label = 1 AND is_deleted = 0) AS 正样本,
    (SELECT COUNT(*) FROM commit_info WHERE defect_label = 0 AND is_deleted = 0) AS 负样本,
    (SELECT COUNT(*) FROM commit_info WHERE defect_label IS NULL AND is_deleted = 0) AS 未标注;
    
    
 
 SET FOREIGN_KEY_CHECKS = 1;
