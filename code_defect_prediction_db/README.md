# 代码缺陷预测系统 · 数据库表说明

- **数据库**：`code_defect_prediction_db`
- **环境**：MySQL 8.x / InnoDB / utf8mb4
- **表数量**：12 张
- **业务主线**：用户 → 项目 → 提交 → 文件/特征 → 模型 → 预测 → 解释

全部表围绕上述主线展开，可分为五层：

1. 账号与权限
2. 代码数据采集主干
3. 模型与预测推理
4. 任务与审计旁路
5. 标注与外部数据

---

## 一、账号与权限（1 张）

### 1. sys_user（系统用户表）

系统登录账号的唯一来源。存用户名、密码哈希、角色（admin/testuser）、邮箱、手机号、账号状态等。`username` / `email` / `phone` 各自唯一。是 `project.created_by`、`analysis_task.created_by` 的引用源头。

---

## 二、代码数据采集主干（4 张，外键串联的核心链路）

### 2. project（代码项目表）

一个被纳入监控的 Git 仓库。记录项目名、project_key、仓库 url、分支、开发语言、本地克隆路径 local_path、状态等。`project_key` 全局唯一。`created_by` 引用 sys_user；删除用户时该字段置空（**ON DELETE SET NULL**）。

### 3. commit_info（Git Commit 提交信息表）— 主干核心

每个提交一行：commit_hash、提交信息、作者、提交时间、增删行数等。最关键的两列：

- **defect_label** —— 缺陷标签：`1`=缺陷，`0`=干净，`NULL`=未标注；
- **label_source** —— 标签来源：`SZZ` / `MANUAL` / `DATASET`。

模型训练宇宙只认 `defect_label IN (0,1)` 的提交，此列是标签唯一权威来源。`project_id` 引用 project，随项目级联删除；`(project_id, commit_hash)` 唯一。

### 4. commit_file（Commit 修改文件明细表）

一个提交改动了哪些文件：新旧路径、文件名、diff 文本、文件类型等。与 commit_info 为一对多；`commit_id` 引用 commit_info，级联删除。

### 5. feature_data（Commit 传统代码特征表）

存提交的 15 维 JIT 缺陷特征（la/ld/nf/age/exp 等），支持同一提交的多版本特征（feature_version）。`commit_id` 引用 commit_info，级联删除；`(commit_id, feature_version)` 唯一。

---

## 三、模型与预测推理（3 张）

### 6. model_info（AI 预测模型信息表）

登记每个训练产出的模型：模型名、model_code、版本、框架（XGBoost/LR 等）、模型文件路径、训练样本数、ROC/F1 等指标、状态、`is_default`。`is_default=1` 即当前线上激活模型（Final Fusion 唯一激活）。`(model_code, model_version)` 唯一。

> 注意：模型权重文件存磁盘 `models/` 目录，数据库只登记元数据，**文件不入库**。

### 7. prediction_result（代码缺陷预测及 LLM 解释结果表）

每次在线预测产生一条：缺陷概率、预测标签、风险等级、使用的模型、LLM 风险解释文本及其生成状态等。

- `commit_id` 引用 commit_info（级联删除）；
- `model_id` 引用 model_info，约束为 **RESTRICT** —— 模型一旦被预测结果引用就禁止物理删除；
- `(commit_id, model_id)` 唯一。

### 8. shap_result（SHAP 模型可解释分析结果表）

存一次预测的 SHAP 解释：Top N 特征贡献、基准值、log-odds、语义贡献等。`prediction_id` 引用 prediction_result，随预测结果级联删除。

---

## 四、任务与审计旁路（2 张，不挂接提交主干）

### 9. analysis_task（项目代码分析任务表）

批量采集 / 代码分析的异步任务记录：任务号、所属项目、状态、进度、发起人等。`task_no` 唯一；`project_id` 引用 project（级联删除），`created_by` 引用 sys_user（删除用户时置空）。

### 10. sys_operation_log（操作审计日志表）

纯审计日志：谁在什么时间执行了什么操作。无任何外键，独立存在，不影响主干数据。

---

## 五、标注与外部数据（2 张）

### 11. szz_review_decision（SZZ 审核决策表）

记录人工对 SZZ 自动追溯候选的"接受 / 驳回"结论，`(project_id, commit_id)` 唯一。它只保存审核决定本身；审核接受后，最终缺陷标签回写到 `commit_info.defect_label=1 / label_source=SZZ`。该表与提交之间**无外键约束**。

### 12. external_dataset_sample（外部公开数据集样本表）

导入的外部公开数据集样本（如 MOJ_SDP），独立留档，仅用于基线实验对比，**不进入 Final Fusion 的训练宇宙**。与主干表无外键关联。

---

## 完整 ER 图

下图展示带外键的主干实体及删除行为；三张无外键旁路表在图后单独说明。

```mermaid
erDiagram
    sys_user ||--o{ project          : "created_by (SET NULL)"
    sys_user ||--o{ analysis_task    : "created_by (SET NULL)"
    project  ||--o{ analysis_task    : "project_id (CASCADE)"
    project  ||--o{ commit_info      : "project_id (CASCADE)"
    commit_info ||--o{ commit_file   : "commit_id (CASCADE)"
    commit_info ||--o{ feature_data  : "commit_id (CASCADE)"
    commit_info ||--o{ prediction_result : "commit_id (CASCADE)"
    model_info   ||--o{ prediction_result : "model_id (RESTRICT)"
    prediction_result ||--o{ shap_result : "prediction_id (CASCADE)"

    sys_user {
        bigint   id PK
        varchar  username UK
        varchar  role
        tinyint  status
    }
    project {
        bigint   id PK
        varchar  project_key UK
        varchar  url
        varchar  branch
        varchar  language
        bigint   created_by FK
    }
    analysis_task {
        bigint   id PK
        varchar  task_no UK
        bigint   project_id FK
        bigint   created_by FK
        varchar  status
    }
    commit_info {
        bigint   id PK
        bigint   project_id FK
        varchar  commit_hash
        tinyint  defect_label
        varchar  label_source
    }
    commit_file {
        bigint   id PK
        bigint   commit_id FK
        varchar  new_file_path
        text     diff_text
    }
    feature_data {
        bigint   id PK
        bigint   commit_id FK
        double   la
        double   complexity
        json     extra_features
        varchar  feature_version
    }
    model_info {
        bigint   id PK
        varchar  model_code
        varchar  model_version
        varchar  framework
        tinyint  is_default
    }
    prediction_result {
        bigint   id PK
        bigint   commit_id FK
        bigint   model_id FK
        decimal  defect_probability
        varchar  risk_level
    }
    shap_result {
        bigint   id PK
        bigint   prediction_id FK
        varchar  feature_name
        varchar  feature_value
        double   shap_value
        varchar  contribution
        int      rank_no
    }
```

**无外键的旁路表（逻辑关联，不进入上图）：**

| 表                        | 关联方式                                             | 说明                                                         |
| ------------------------- | ---------------------------------------------------- | ------------------------------------------------------------ |
| `szz_review_decision`     | 逻辑关联 project + commit，UK(project_id, commit_id) | 保存 SZZ 人工审核结论，接受后回写 commit_info.defect_label=1 |
| `external_dataset_sample` | 无关联                                               | 外部数据集留档，仅用于基线实验，不进 Final Fusion 训练宇宙   |
| `sys_operation_log`       | 无关联                                               | 操作审计日志，完全独立                                       |

---

## 关键约束记忆

1. **标签唯一权威来源**：`commit_info.defect_label`（1/0/NULL）+ `label_source`。
2. **模型权重文件在磁盘 `models/`**，`model_info` 只存元数据，文件不入库。
3. **级联删除链**：project → commit_info → commit_file / feature_data / prediction_result → shap_result 一路级联。
4. **model_info 被 RESTRICT 保护**：被 prediction_result 引用的模型不可物理删除。
5. **sys_user 被引用处删除时 SET NULL**；三张旁路表（日志 / SZZ 决定 / 外部样本）无外键。

---

## 数据重置指引（哪些表可以清空）

> 下列行数为某一时刻的实测值，仅用于量级参考，实际以 `COUNT(*)` 为准。
> **任何重置前先备份**：`mysqldump -uroot -p code_defect_prediction_db > before_reset.sql`。

### 🟢 一级：随时可重置（派生数据 / 日志，清空无积累损失）

| 表                  | 说明                                                                     |
| ------------------- | ------------------------------------------------------------------------ |
| `sys_operation_log` | 纯操作审计日志，删除无任何功能影响。                                     |
| `analysis_task`     | 异步任务记录，可随时清空。                                               |
| `prediction_result` | 在线预测结果，可重新"发起预测"生成。删除会**级联**自动清空 shap_result。 |
| `shap_result`       | SHAP 为预测附属结果，随预测重算；一般无需单独清（随上一张级联）。        |

这一级是"清理测试痕迹"的安全区。

### 🟡 二级：可重置，但删的是可重算的原料，需要时间重新生成

| 表                        | 重置代价                                                                                                                                                              |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `feature_data`            | 15 维 JIT 特征，重跑特征提取即可恢复（较快）。                                                                                                                        |
| `commit_file`             | 体量最大（diff 文本，已开启 InnoDB COMPRESSED 压缩）。可依据磁盘 `repositories/` 的 Git 历史重新解析，但全量重算耗时；重算完成前前端 diff 展示、CodeBERT 编码不可用。 |
| `external_dataset_sample` | 外部公开数据集（MOJ_SDP），跑导入脚本可恢复；本就不参与 Final Fusion 训练，删除无感。                                                                                 |

### 🟠 三级：强烈不建议重置（含人工成果）

| 表                    | 原因                                                                                                                                                                                                                                  |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `commit_info`         | 主干核心。保存提交历史与全部人工标签（SZZ 正样本 / MANUAL 负样本）。清空等于标注与训练成果全部作废。若只想"标签清零、重新标注"，应使用 `UPDATE commit_info SET defect_label=NULL, label_source=NULL;`（保留提交历史），而非清空整表。 |
| `szz_review_decision` | 人工 SZZ 审核决策记录。                                                                                                                                                                                                               |
| `project`             | 删除会**级联清空**所有 commit_info / commit_file / feature_data / prediction_result，等于删掉整个项目库。                                                                                                                             |

### 🔴 四级：不要重置

- `sys_user`：登录账号（admin/testuser），清空后无法登录。
- `model_info`：模型登记与**线上激活记录**（`is_default`）。被 prediction_result 以 **RESTRICT** 保护，直接 TRUNCATE 会被数据库拒绝；旧模型只能"停用 / 归档"，不能物理删除。

### 按目的选择

1. **只清预测测试记录**：清一级的 `prediction_result`（连带 shap_result）与日志即可。
2. **重新训练但保留原料**：无需重置任何表，直接重跑数据集构建 / 训练流程。
3. **回到全新空库**：不要逐表 TRUNCATE（外键依赖易报错），应重新执行 `code_defect_prediction_db.sql` 整库重建。该脚本默认带**防全选误执行保险**，重建前必须先把脚本顶部的开关 `@confirm_rebuild` 由 `0` 改为 `1`（详见文末[「建库脚本安全保险」](#建库脚本安全保险防全选误执行)）。
4. **腾磁盘**：优先对大表使用 InnoDB 压缩（`ROW_FORMAT=COMPRESSED`），而非删数据。

> 操作提示：InnoDB 下被外键引用的父表不能直接 TRUNCATE；确需批量清空时按依赖反序删除，或在受控情况下临时 `SET FOREIGN_KEY_CHECKS = 0`（务必随后恢复为 1）。

---

## 建库脚本安全保险（防全选误执行）

`code_defect_prediction_db.sql` 里含有 `DROP DATABASE` 这类**一旦全选执行就会删掉整库**的语句。为防止在 Navicat / DataGrip / mysql CLI 里手滑"全选 → 运行"，脚本内置了一道总开关保险。

### 为什么不是"在顶部写一句报错来中断"

单纯在脚本开头放一条会报错的语句并不可靠：多数客户端都提供"遇到错误继续执行下一条"的选项（Navicat 运行时即可勾选），一旦勾选，顶部报错被跳过后，后面的 `DROP DATABASE` 照样执行。因此本脚本采用更彻底的思路——**让破坏性语句在未确认时本身就不成立**，与客户端的错误处理设置无关。

### 一个开关，两种模式

脚本顶部（第 25 行附近）有一个会话变量，默认安全：

```sql
SET @confirm_rebuild := 0;   -- 0=安全模式（默认）；1=确认重建
```

| 开关取值                           | 全选执行的效果                                                                                                                                                                                                                                                              |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `@confirm_rebuild = 0`（默认）     | `DROP DATABASE` 与 11 张表的 `DROP TABLE` 被**替换成一条提示 SELECT，物理上不执行**；`CREATE DATABASE/TABLE` 因带 `IF NOT EXISTS` 遇到已存在对象直接跳过；初始化数据用 `INSERT IGNORE` 已存在则跳过。**现有库、表结构、数据零改动**，只有末尾的只读检查 SELECT 正常出结果。 |
| `@confirm_rebuild = 1`（确认重建） | `DROP DATABASE` 真正执行 → 删除整库 → 重新 `CREATE DATABASE` 并建 11 张空表 → 写入初始模型与 admin/testuser。**此操作会清空全部业务数据**。                                                                                                                                 |

### 确实要整库重建时（解除保险）

1. 打开 `code_defect_prediction_db.sql`，把顶部的 `SET @confirm_rebuild := 0;` 手动改为 `SET @confirm_rebuild := 1;`；
2. 在**同一个查询窗口 / 同一次连接**中全选执行（`@confirm_rebuild` 是会话变量，断开重连会失效并回到安全分支）；
3. 重建完成后，建议把开关改回 `0`，避免下次又处于危险状态。

> 建议重建前仍先备份：`mysqldump -uroot -p code_defect_prediction_db > before_rebuild.sql`。

### 实现方式（对应脚本内容）

- **条件动态执行**：用 `SET @sql := IF(@confirm_rebuild=1, 'DROP DATABASE ...', 'SELECT ''...已跳过...''')` + `PREPARE / EXECUTE`，开关不为 1 时准备并执行的是提示 SELECT，而不是 DROP；
- **11 张表的 DROP 合并为一条**同样受开关保护的动态语句（`external_dataset_sample` 不在本建库脚本中，故不在其列）；
- 所有 `CREATE DATABASE` / `CREATE TABLE` 均加 `IF NOT EXISTS`，两段初始化 `INSERT`（model_info、sys_user）均为 `INSERT IGNORE`，保证安全模式可反复执行而不报错、不覆盖。

### 已做的验证

- 用一次性测试库分别验证开关两分支：`=0` 时库与数据完好，`=1` 时库被正常删除；
- 将**整份脚本以默认 `=0` 全选实跑**现网库，执行前后 12 张表行数、正/负标签数（2656 / 7965）、默认激活模型（id=10）、admin/testuser 用户**完全一致，零变化**。
