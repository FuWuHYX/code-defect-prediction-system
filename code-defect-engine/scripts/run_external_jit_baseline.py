# -*- coding: utf-8 -*-
"""纯 JIT 外部数据基线实验（MOJ_SDP Apache Commons 6 项目，3898 样本）。

定位（论文实验用，与线上预测完全隔离）：
    - 只读 MySQL external_dataset_sample、data/fusion/fusion_dataset.npz、
      以及现有本地模型文件（只读反向迁移测试）；
    - 不写 model_info；不写 models/ 目录；不调用 / 不修改 Final Fusion 任何链路；
    - 全部产物落在 results/external_jit_baseline/。

四组实验（统一 seed=42，与系统 final_fusion_comparison 口径一致）：
    A. WP  官方划分：external train(3113) -> test(785)，两种模型
    B. CP  跨项目 LOPO：留一项目测试，其余 5 个训练，6 折汇总（pooled + mean±std）
    C. XD  跨域：全部 3898 外部样本训练 -> 本系统同一测试集(10 条，
       commit_ids 与 final_fusion_comparison 完全相同)直接对比现有 7 个模型；
       另在本地全部 64 条上给补充指标（标注 non-comparable）
    D. RT  反向迁移：加载本系统 xgboost-fusion_v4（15 维 JIT）-> 外部 test(785)

模型（严格对齐系统现有超参，不调参）：
    LogReg-JIT  : StandardScaler + LogisticRegression(max_iter=1000,
                  class_weight='balanced')        # 对齐 Final Fusion-LR
    XGBoost-JIT : BASELINE_PARAMS（200/6/0.1, subsample=colsample=0.8,
                  eval_metric=logloss, random_state=42）  # 对齐 XGBoost Baseline

注意：外部样本 complexity / method_count 两维恒为 0（数据集不含该指标），
     13 个有效维与本系统 FEATURE_NAMES 语义对齐。

用法：
    python scripts/run_external_jit_baseline.py
    python scripts/run_external_jit_baseline.py --no-rt   # 跳过反向迁移
"""

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pymysql  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import (  # noqa: E402
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402
from xgboost import XGBClassifier  # noqa: E402

from app.finetune.finetune_config import DB_CONFIG  # noqa: E402
from app.model.xgboost_trainer import BASELINE_PARAMS  # noqa: E402
from app.schemas.model_schema import FEATURE_NAMES  # noqa: E402

SEED = 42
DATASET_NAME = "moj-sdp-apache-commons"
OUT_DIR = BASE_DIR / "results" / "external_jit_baseline"
MODEL_DIR = OUT_DIR / "models"
FUSION_NPZ = BASE_DIR / "data" / "fusion" / "fusion_dataset.npz"
LOCAL_XGB15 = BASE_DIR / "models" / "xgboost-fusion_v4.json"
EXISTING_CMP_JSON = BASE_DIR / "results" / "final_fusion_comparison.json"
METRICS_CSV = OUT_DIR / "external_jit_baseline_metrics.csv"
REPORT_JSON = OUT_DIR / "external_jit_baseline_report.json"

MODEL_LABELS = {
    "logreg": "LogReg-JIT(15)",
    "xgb": "XGBoost-JIT(15)",
}


# ---------------------------------------------------------------- 数据加载
def load_external():
    """从 external_dataset_sample 读 MOJ_SDP 样本，返回按官方 split 的数组。"""
    cfg = dict(DB_CONFIG)
    cfg["cursorclass"] = pymysql.cursors.DictCursor
    conn = pymysql.connect(**cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT project_name, sample_id, label, features_json
                FROM external_dataset_sample
                WHERE dataset_name = %s
                ORDER BY id
                """,
                (DATASET_NAME,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    if not rows:
        raise RuntimeError(
            f"external_dataset_sample 中没有 {DATASET_NAME}，请先执行 "
            "import_external_dataset.py --apply"
        )

    records = []
    for r in rows:
        proj, split, _idx = r["sample_id"].split("#", 2)
        feat = json.loads(r["features_json"])
        records.append({
            "project": r["project_name"],
            "split": split,
            "label": int(r["label"]),
            "x": np.array([float(feat[k]) for k in FEATURE_NAMES], dtype=np.float64),
        })
    return records


def split_arrays(records, projects=None, split=None):
    sel = [
        r for r in records
        if (projects is None or r["project"] in projects)
        and (split is None or r["split"] == split)
    ]
    X = np.vstack([r["x"] for r in sel])
    y = np.array([r["label"] for r in sel], dtype=np.int64)
    projects_arr = np.array([r["project"] for r in sel])
    return X, y, projects_arr


# ---------------------------------------------------------------- 模型工厂
def make_logreg():
    return Pipeline([
        ("scaler", StandardScaler()),
        ("lr", LogisticRegression(max_iter=1000, class_weight="balanced",
                                  random_state=SEED)),
    ])


def make_xgb(**overrides):
    params = {**BASELINE_PARAMS, "random_state": SEED, **overrides}
    return XGBClassifier(**params)


def fit_model(kind, X, y):
    if kind == "logreg":
        m = make_logreg()
    elif kind == "xgb":
        neg = int((y == 0).sum())
        pos = int((y == 1).sum())
        # 对齐 Final Fusion-XGBoost 的不平衡处理（按训练段正负比）
        m = make_xgb(scale_pos_weight=round(neg / pos, 4) if pos else 1.0,
                     n_jobs=1)
    else:
        raise ValueError(kind)
    m.fit(X, y)
    return m


def proba(model, X):
    return np.asarray(model.predict_proba(X))[:, 1]


# ---------------------------------------------------------------- 指标
def metric_pack(y_true, y_score, threshold=0.5):
    y_true = np.asarray(y_true, dtype=np.int64)
    y_score = np.asarray(y_score, dtype=np.float64)
    y_pred = (y_score >= threshold).astype(np.int64)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {
        "n_test": int(len(y_true)),
        "n_pos": int(y_true.sum()),
        "pos_rate": round(float(y_true.mean()), 4),
        "accuracy": round(float((y_pred == y_true).mean()), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, y_score)), 4),
        "pr_auc": round(float(average_precision_score(y_true, y_score)), 4),
        "tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp),
    }


# ---------------------------------------------------------------- 实验
def experiment_wp(records):
    """A. 官方 train/test 划分（WP）。"""
    X_tr, y_tr, _ = split_arrays(records, split="train")
    X_te, y_te, _ = split_arrays(records, split="test")
    out = {"train_samples": int(len(y_tr)), "test_samples": int(len(y_te)),
           "train_pos": int(y_tr.sum()), "test_pos": int(y_te.sum()), "models": {}}
    fitted = {}
    for kind, label in MODEL_LABELS.items():
        model = fit_model(kind, X_tr, y_tr)
        out["models"][label] = metric_pack(y_te, proba(model, X_te))
        fitted[kind] = model
    return out, fitted


def experiment_lopo(records):
    """B. 留一项目跨项目（CP-LOPO）。"""
    projects = sorted({r["project"] for r in records})
    result = {"folds": [], "pooled": {}, "per_project_mean_std": {}}
    pooled = {k: {"y": [], "p": []} for k in MODEL_LABELS}
    fold_metrics = {k: [] for k in MODEL_LABELS}

    for hold in projects:
        train_p = [p for p in projects if p != hold]
        X_tr, y_tr, _ = split_arrays(records, projects=train_p)
        X_te, y_te, pte = split_arrays(records, projects=[hold])
        fold = {"holdout_project": hold, "train_samples": int(len(y_tr)),
                "test_samples": int(len(y_te)), "test_pos": int(y_te.sum()),
                "models": {}}
        for kind, label in MODEL_LABELS.items():
            model = fit_model(kind, X_tr, y_tr)
            p = proba(model, X_te)
            m = metric_pack(y_te, p)
            fold["models"][label] = m
            fold_metrics[kind].append(m)
            pooled[kind]["y"].append(y_te)
            pooled[kind]["p"].append(p)
        result["folds"].append(fold)

    for kind, label in MODEL_LABELS.items():
        y_all = np.concatenate(pooled[kind]["y"])
        p_all = np.concatenate(pooled[kind]["p"])
        result["pooled"][label] = metric_pack(y_all, p_all)
        ms = fold_metrics[kind]
        result["per_project_mean_std"][label] = {
            metric: {
                "mean": round(float(np.mean([m[metric] for m in ms])), 4),
                "std": round(float(np.std([m[metric] for m in ms], ddof=0)), 4),
            }
            for metric in ("roc_auc", "pr_auc", "f1", "precision", "recall", "accuracy")
        }
    return result


def experiment_cross_domain(records):
    """C. 外部 3898 训练 -> 本系统 npz 同一测试集 10 条（XD）。"""
    X_all, y_all, _ = split_arrays(records)
    npz = np.load(FUSION_NPZ, allow_pickle=True)
    jit = np.asarray(npz["jit_features"], dtype=np.float64)
    yloc = np.asarray(npz["labels"], dtype=np.int64)
    tags = np.asarray(npz["split"])
    test_ids = np.asarray(npz["test_commit_ids"]).tolist()

    te_mask = tags == "test"
    out = {
        "local_npz": str(FUSION_NPZ.relative_to(BASE_DIR)),
        "same_test_commit_ids_as_final_fusion_comparison": test_ids,
        "external_train_samples": int(len(y_all)),
        "external_train_pos": int(y_all.sum()),
        "models": {},
    }
    fitted_all = {}
    for kind, label in MODEL_LABELS.items():
        model = fit_model(kind, X_all, y_all)
        fitted_all[kind] = model
        out["models"][label] = {
            "local_test10": metric_pack(yloc[te_mask], proba(model, jit[te_mask])),
            "local_all64_non_comparable": metric_pack(yloc, proba(model, jit)),
        }
    return out, fitted_all


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-rt", action="store_true", help="跳过反向迁移实验 D")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print("=" * 78)
    print("External JIT Baseline Experiments (MOJ_SDP, pure 15-dim JIT, seed=42)")
    print("=" * 78)

    records = load_external()
    n_pos = sum(r["label"] for r in records)
    print(f"loaded external samples: {len(records)} (defect={n_pos}, "
          f"clean={len(records)-n_pos})")

    report = {
        "generated_time": started,
        "dataset": DATASET_NAME,
        "storage": "external_dataset_sample (isolated, commit_info / model_info untouched)",
        "features": f"{len(FEATURE_NAMES)} JIT dims aligned with FEATURE_NAMES; "
                    "complexity/method_count absent in source -> 0.0",
        "random_seed": SEED,
        "threshold": 0.5,
    }
    flat_rows = []

    def add_row(exp, model, target, metrics, note=""):
        row = {"experiment": exp, "model": model, "eval_target": target, "note": note}
        row.update(metrics)
        flat_rows.append(row)

    # ---- A. WP ----
    print("\n[A] Within-project official split (train=3113 -> test=785)")
    wp, wp_models = experiment_wp(records)
    report["A_within_project_official_split"] = wp
    for label, m in wp["models"].items():
        print(f"    {label:16s} AUC={m['roc_auc']:.4f} PRAUC={m['pr_auc']:.4f} "
              f"F1={m['f1']:.4f} P={m['precision']:.4f} R={m['recall']:.4f} "
              f"ACC={m['accuracy']:.4f}")
        add_row("A_WP_official_split", label, "external_test_785", m)

    # ---- B. LOPO ----
    print("\n[B] Cross-project leave-one-project-out (6 folds)")
    cp = experiment_lopo(records)
    report["B_cross_project_LOPO"] = cp
    for label, m in cp["pooled"].items():
        ms = cp["per_project_mean_std"][label]
        print(f"    {label:16s} pooled AUC={m['roc_auc']:.4f} PRAUC={m['pr_auc']:.4f} "
              f"F1={m['f1']:.4f} | per-project AUC={ms['roc_auc']['mean']:.4f}"
              f"±{ms['roc_auc']['std']:.4f} F1={ms['f1']['mean']:.4f}"
              f"±{ms['f1']['std']:.4f}")
        add_row("B_CP_LOPO", label, "pooled_6_projects", m, "pooled predictions")
        for fold in cp["folds"]:
            add_row("B_CP_LOPO_fold", label, f"holdout={fold['holdout_project']}",
                    fold["models"][label])

    # ---- C. 跨域 ----
    print("\n[C] Cross-domain: external 3898 train -> local same test set (10 commits)")
    xd, all_models = experiment_cross_domain(records)
    report["C_cross_domain_external_to_local"] = xd
    for label, parts in xd["models"].items():
        m10 = parts["local_test10"]
        m64 = parts["local_all64_non_comparable"]
        print(f"    {label:16s} test10 AUC={m10['roc_auc']:.4f} F1={m10['f1']:.4f} "
              f"ACC={m10['accuracy']:.4f} (tp={m10['tp']},fp={m10['fp']},"
              f"fn={m10['fn']},tn={m10['tn']}) | all64 AUC={m64['roc_auc']:.4f}")
        add_row("C_XD_external_to_local", label, "local_test_10_same_set", m10)
        add_row("C_XD_external_to_local", label, "local_all_64", m64,
                "non-comparable split (train commits included)")

    # ---- D. 反向迁移 ----
    if not args.no_rt:
        print(f"\n[D] Reverse transfer: local {LOCAL_XGB15.name} -> external test 785")
        if LOCAL_XGB15.exists():
            X_te, y_te, _ = split_arrays(records, split="test")
            local_model = XGBClassifier()
            local_model.load_model(str(LOCAL_XGB15))
            mrt = metric_pack(y_te, proba(local_model, X_te))
            print(f"    XGBoost-JIT(15)  AUC={mrt['roc_auc']:.4f} PRAUC={mrt['pr_auc']:.4f} "
                  f"F1={mrt['f1']:.4f} ACC={mrt['accuracy']:.4f}")
            report["D_reverse_transfer_local_to_external"] = {
                "local_model": str(LOCAL_XGB15.relative_to(BASE_DIR)),
                "eval_target": "external_test_785",
                "metrics": mrt,
            }
            add_row("D_RT_local_to_external", "XGBoost-JIT(15)-local-v4",
                    "external_test_785", mrt, "model trained on local 44 commits")
        else:
            print("    skipped (local model file not found)")
            report["D_reverse_transfer_local_to_external"] = {
                "skipped": True, "reason": f"{LOCAL_XGB15.name} not found"}

    # ---- 现有系统模型在同一 test10 上的指标快照（只读引用，便于并排对比）----
    if EXISTING_CMP_JSON.exists():
        existing = json.load(open(EXISTING_CMP_JSON, encoding="utf-8"))
        rows = existing.get("models") or existing.get("comparison") or []
        snapshot = []
        if isinstance(rows, list):
            for r in rows:
                mm = r.get("metrics", {})
                cm = mm.get("confusion_matrix")
                item = {
                    "model_name": r.get("model_name"),
                    "model_code": r.get("model_code"),
                    "input_features": r.get("input_features"),
                    "test_samples": r.get("test_samples"),
                    "accuracy": mm.get("accuracy"),
                    "precision": mm.get("precision"),
                    "recall": mm.get("recall"),
                    "f1": mm.get("f1"),
                    "roc_auc": mm.get("roc_auc"),
                    "pr_auc": mm.get("pr_auc"),
                }
                if isinstance(cm, list) and len(cm) == 2:
                    item["tn"], item["fp"] = cm[0]
                    item["fn"], item["tp"] = cm[1]
                snapshot.append(item)
        if snapshot:
            report["existing_system_models_on_same_local_test10"] = snapshot
            print("\n[Ref] Existing system models on the SAME local test10 "
                  "(final_fusion_comparison):")
            for s in snapshot:
                print(f"    {str(s.get('model_name')):38s} "
                      f"AUC={s.get('roc_auc'):.4f} F1={s.get('f1'):.4f} "
                      f"ACC={s.get('accuracy'):.4f}")

    # ---- 落盘 ----
    with open(REPORT_JSON, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    fieldnames = ["experiment", "model", "eval_target", "note",
                  "n_test", "n_pos", "pos_rate",
                  "accuracy", "precision", "recall", "f1",
                  "roc_auc", "pr_auc", "tn", "fp", "fn", "tp"]
    with open(METRICS_CSV, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(flat_rows)

    # 模型存档（results 内，线上 resolver 只识别 models/final-fusion-*，零影响）
    import joblib
    joblib.dump(wp_models["logreg"], MODEL_DIR / "external-jit-logreg_wp.joblib")
    wp_models["xgb"].save_model(str(MODEL_DIR / "external-jit-xgboost_wp.json"))
    all_models["xgb"].save_model(str(MODEL_DIR / "external-jit-xgboost_alldomain.json"))
    joblib.dump(all_models["logreg"], MODEL_DIR / "external-jit-logreg_alldomain.joblib")

    print("\n" + "=" * 78)
    print(f"[REPORT] {REPORT_JSON.relative_to(BASE_DIR)}")
    print(f"[CSV]    {METRICS_CSV.relative_to(BASE_DIR)}")
    print(f"[MODELS] {MODEL_DIR.relative_to(BASE_DIR)}/ (offline only; "
          "model_info / models/ untouched)")
    print("DONE")


if __name__ == "__main__":
    main()
