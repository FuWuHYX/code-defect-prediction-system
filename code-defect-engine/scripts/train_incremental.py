"""增量训练统一入口（XGBoost / SEMANTIC_SGD / FUSION_SGD）。

用法：
    # XGBoost 三组增量（旧模型 + 新数据 → 只新增树 → v{N}_incremental）
    python scripts/train_incremental.py --family xgboost-fusion \
        --base-model models/xgboost-fusion_v3.json \
        --base-dataset dataset_v001 --dataset-version dataset_v002

    # CodeBERT Semantic SGD 增量（SEMANTIC_SGD，不替换既有 LR）
    python scripts/train_incremental.py --family semantic-sgd \
        --base-model models/codebert-semantic-lr_v2.joblib \
        --base-dataset dataset_v001 --dataset-version dataset_v002

    # Final Fusion SGD 增量（FUSION_SGD，783 维）+ 跨项目 holdout 口径
    python scripts/train_incremental.py --family fusion-sgd \
        --base-model models/final-fusion-lr_v1.joblib \
        --base-dataset dataset_v001 --dataset-version dataset_v002 \
        --holdout-projects spring-cloud-gateway

    # 防灾预检：只输出 delta / 类别统计 / 口径样本数，不训练不落盘
    python scripts/train_incremental.py --family xgboost-fusion ... --dry-run

行为约定：
    - 旧模型文件只读；新模型保存 {stem}_v{N}_incremental.*（绝不覆盖）；
    - 训练集 = 新数据集 train 段 + 按 REPLAY_RATIO 抽样的旧 train 段
      （环境变量 INCREMENTAL_REPLAY_RATIO，默认 0.3）；
    - 混合集单类别直接拒绝训练；评估四口径写 results/incremental/v1_vs_v2.*。
"""

import argparse
import sys
from pathlib import Path
from time import perf_counter

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FAMILIES = {
    "xgboost-code": {"kind": "xgboost", "stem": "xgboost-code",
                     "base_code": "xgboost-code", "display": "XGBoost-Code"},
    "xgboost-history": {"kind": "xgboost", "stem": "xgboost-history",
                        "base_code": "xgboost-history", "display": "XGBoost-History"},
    "xgboost-fusion": {"kind": "xgboost", "stem": "xgboost-fusion",
                       "base_code": "xgboost-fusion", "display": "XGBoost-Fusion"},
    "semantic-sgd": {"kind": "sgd", "stem": "codebert-semantic-sgd",
                     "model_code": "CODEBERT_SEMANTIC_SGD",
                     "display": "CodeBERT Semantic SGD"},
    "fusion-sgd": {"kind": "sgd", "stem": "final-fusion-sgd",
                   "model_code": "FINAL_FUSION_SGD",
                   "display": "Final Fusion SGD"},
}

XGB_GROUP_BY_FAMILY = {
    "xgboost-code": "CODE",
    "xgboost-history": "HISTORY",
    "xgboost-fusion": "FUSION",
}


def parse_args():
    p = argparse.ArgumentParser(description="Incremental training (XGBoost / SGD)")
    p.add_argument("--family", required=True, choices=sorted(FAMILIES))
    p.add_argument("--base-model", required=True, help="旧模型文件（只读）")
    p.add_argument("--base-dataset", required=True,
                   help="基线数据集版本（如 dataset_v001，取其 test/train）")
    p.add_argument("--dataset-version", required=True,
                   help="新数据集版本（如 dataset_v002，取其 train/val/test）")
    p.add_argument("--replay-ratio", type=float, default=None,
                   help="旧 train 回放比例（默认 INCREMENTAL_REPLAY_RATIO=0.3）")
    p.add_argument("--epochs", type=int, default=3,
                   help="SGD partial_fit 轮数（默认 3）")
    p.add_argument("--scale-pos-weight", type=float, default=None,
                   help="XGBoost 增量的正类权重（默认按混合集正负比）")
    p.add_argument("--holdout-projects", default=None,
                   help="逗号分隔 project_key，追加 project_holdout 评估口径")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--no-register-db", action="store_true",
                   help="不写 model_info（默认写库）")
    p.add_argument("--dry-run", action="store_true",
                   help="只做 delta / 类别防灾 / 口径预检，不训练不保存")
    return p.parse_args()


def make_feature_builder(family: str, encoder=None):
    """按 family 构建特征：samples -> (X, y)。"""
    from app.schemas.model_schema import FEATURE_GROUPS, FEATURE_NAMES

    if family in XGB_GROUP_BY_FAMILY:
        col_index = {n: i for i, n in enumerate(FEATURE_NAMES)}
        col_sel = [col_index[c] for c in FEATURE_GROUPS[XGB_GROUP_BY_FAMILY[family]]]

        def build(samples):
            jit = np.vstack([np.asarray(s.jit, dtype=np.float32) for s in samples])
            bad = int((~np.isfinite(jit)).sum())
            if bad:
                raise ValueError(f"JIT 特征存在 NaN/Inf 单元格 {bad} 个，拒绝训练")
            return jit[:, col_sel], np.array(
                [s.label for s in samples], dtype=np.int64
            )
        return build

    from app.finetune.dataset_loader import dataset_sample_to_commit_sample
    from app.finetune.semantic_cache import get_or_generate_embeddings

    def build(samples):
        cs = [dataset_sample_to_commit_sample(s) for s in samples]
        emb, _stats = get_or_generate_embeddings(
            cs, encoder=encoder, expected_dim=768
        )
        if family == "semantic-sgd":
            X = emb.astype(np.float32)
        else:  # fusion-sgd：15 JIT + 768 CLS = 783
            jit = np.vstack([np.asarray(s.jit, dtype=np.float32) for s in samples])
            X = np.hstack([jit, emb]).astype(np.float32)
        return X, np.array([s.label for s in samples], dtype=np.int64)
    return build


def main():
    args = parse_args()
    spec = FAMILIES[args.family]

    from app.core.logger import get_logger
    logger = get_logger("train_incremental")

    from app.core.config import BASE_DIR
    from app.dataset_versioning.builder import load_split_ids
    from app.incremental.delta import (
        REPLAY_RATIO_DEFAULT,
        build_replay_mix,
        compute_dataset_delta,
        load_samples_by_version,
    )
    from app.incremental.evaluation import (
        build_eval_scopes,
        build_report,
        evaluate_scopes,
        write_v1_vs_v2,
    )
    from app.incremental.trainer import (
        IncrementalTrainError,
        check_incremental_balance,
    )
    from app.model.model_evaluator import evaluate
    from app.retrain.retrain_config import MODELS_DIR

    base_model_path = Path(args.base_model)
    if not base_model_path.is_absolute():
        base_model_path = BASE_DIR / base_model_path

    print("=" * 70)
    print(f"Incremental training: family={args.family}")
    print(f"  base model   : {base_model_path}")
    print(f"  base dataset : {args.base_dataset}")
    print(f"  new dataset  : {args.dataset_version}")
    print("=" * 70)

    # ---- 1) delta + 样本装载 ----
    delta = compute_dataset_delta(args.base_dataset, args.dataset_version)
    base_by_id = load_samples_by_version(args.base_dataset)
    new_by_id = load_samples_by_version(args.dataset_version)
    base_split = load_split_ids(args.base_dataset)
    new_split = load_split_ids(args.dataset_version)

    def take(by_id, ids):
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise IncrementalTrainError(
                f"split 引用了不存在的样本：{missing[:5]}（共 {len(missing)}）"
            )
        return [by_id[i] for i in ids]

    new_train = take(new_by_id, new_split["train"])
    new_val = take(new_by_id, new_split["val"])
    new_test = take(new_by_id, new_split["test"])
    base_train = take(base_by_id, base_split["train"])
    base_test = take(base_by_id, base_split["test"])

    holdout_keys = [
        k.strip() for k in (args.holdout_projects or "").split(",") if k.strip()
    ]
    holdout_samples = [
        s for s in new_by_id.values() if s.project_key in holdout_keys
    ] if holdout_keys else None

    # ---- 2) 回放混合 ----
    replay_ratio = (
        args.replay_ratio if args.replay_ratio is not None
        else REPLAY_RATIO_DEFAULT
    )
    mixed, replay_used = build_replay_mix(
        new_train, base_train, replay_ratio=replay_ratio, seed=args.seed
    )

    # ---- 3) 类别防灾（dry-run 也完整执行）----
    y_new = np.array([s.label for s in new_train], dtype=np.int64)
    y_mixed = np.array([s.label for s in mixed], dtype=np.int64)
    rep_slice = y_mixed[len(y_new):] if replay_used else None
    class_stats = check_incremental_balance(y_new, rep_slice)

    print(f"\n[DELTA] {delta.as_dict()}")
    print(f"[CLASS] {class_stats.as_dict()}")
    print(
        f"[MIX] new_train={len(new_train)} replay={replay_used} "
        f"mixed={len(mixed)} (replay_ratio={replay_ratio})"
    )

    builder = make_feature_builder(args.family)
    scopes = build_eval_scopes(
        base_test_samples=base_test,
        new_val_samples=new_val,
        new_test_samples=new_test,
        new_train_ids=new_split["train"],
        holdout_samples=holdout_samples,
    )
    print("[SCOPES] " + ", ".join(
        f"{k}={len(v['samples'])}" for k, v in scopes.items()
    ))

    if args.dry_run:
        print("\n[DRY-RUN] 预检通过，未训练未落盘。")
        return

    # ---- 4) 训练 ----
    conn = None
    if not args.no_register_db:
        from app.finetune.data_source import connect_db
        conn = connect_db()

    started = perf_counter()
    import re

    m_ver = re.search(
        r"_v(\d+)(?:_incremental)?\.(?:joblib|json)$", base_model_path.name, re.I
    )
    base_version_label = f"v{m_ver.group(1)}" if m_ver else "unknown"
    try:
        X_mix, y_mix = builder(mixed)
        if spec["kind"] == "xgboost":
            from app.incremental.trainer import (
                increment_xgboost,
                register_xgb_incremental,
                save_xgb_incremental,
            )

            model, spw, params = increment_xgboost(
                base_model_path, X_mix, y_mix,
                seed=args.seed, scale_pos_weight=args.scale_pos_weight,
            )
            new_path, meta = save_xgb_incremental(
                model, stem=spec["stem"], models_dir=MODELS_DIR,
                base_model_code=spec["base_code"],
                base_version_label=base_version_label,
                base_model_path=base_model_path,
                base_dataset_version=args.base_dataset,
                new_dataset_version=args.dataset_version,
                incremental_samples=len(new_train),
                replay_samples=replay_used,
                replay_ratio=replay_ratio,
                scale_pos_weight=spw, params=params, conn=conn,
            )
            new_version_label = meta["model_version"]
            if conn is not None:
                X_eval, y_eval = builder(new_test)
                m = evaluate(model, X_eval, y_eval).model_dump(mode="json")
                register_xgb_incremental(
                    conn, display_name=spec["display"],
                    model_code=spec["base_code"],
                    version=new_version_label, file_path=new_path,
                    train_samples=len(mixed), metrics=m,
                    description=(
                        f"{spec['display']} 增量训练（只新增树）；"
                        f"base={base_model_path.name}；"
                        f"base_dataset={args.base_dataset}→"
                        f"{args.dataset_version}；new={len(new_train)} "
                        f"replay={replay_used}(ratio={replay_ratio})；"
                        f"spw={spw}"
                    ),
                )
        else:
            from app.incremental.trainer import (
                increment_sgd,
                load_base_pipeline,
                register_sgd_incremental,
                save_sgd_incremental,
            )

            base_pipeline = load_base_pipeline(base_model_path)
            scaler = base_pipeline.named_steps["scaler"]
            sgd = increment_sgd(
                scaler, X_mix, y_mix,
                seed=args.seed, epochs=args.epochs,
            )
            new_path, meta = save_sgd_incremental(
                scaler, sgd, stem=spec["stem"], models_dir=MODELS_DIR,
                model_code=spec["model_code"], model_name=spec["display"],
                base_model_path=base_model_path,
                base_dataset_version=args.base_dataset,
                new_dataset_version=args.dataset_version,
                incremental_samples=len(new_train),
                replay_samples=replay_used,
                replay_ratio=replay_ratio,
                epochs=args.epochs, seed=args.seed, conn=conn,
            )
            new_version_label = meta["model_version"]
            if conn is not None:
                X_eval, y_eval = builder(new_test)
                m = evaluate(sgd, X_eval, y_eval).model_dump(mode="json")
                register_sgd_incremental(
                    conn, model_name=spec["display"],
                    model_code=spec["model_code"],
                    version=new_version_label, file_path=new_path,
                    train_samples=len(mixed), metrics=m,
                    description=(
                        f"{spec['display']} partial_fit 增量；"
                        f"base={base_model_path.name}（旧 scaler 复用）；"
                        f"base_dataset={args.base_dataset}→"
                        f"{args.dataset_version}；new={len(new_train)} "
                        f"replay={replay_used}(ratio={replay_ratio})；"
                        f"epochs={args.epochs}"
                    ),
                )
        train_seconds = perf_counter() - started
        print(f"\n[SAVED] {new_path} ({new_version_label})")

        # ---- 5) 四口径 v1 vs v2 评估 ----
        import joblib
        import xgboost as xgb

        if spec["kind"] == "xgboost":
            v1_model = xgb.XGBClassifier()
            v1_model.load_model(str(base_model_path))
            v2_model = model
        else:
            v1_model = joblib.load(base_model_path)  # 旧 Pipeline(scaler, LR)
            v2_model = joblib.load(new_path)          # 新 Pipeline(scaler, SGD)

        scopes_v1 = evaluate_scopes(v1_model, scopes, builder)
        scopes_v2 = evaluate_scopes(v2_model, scopes, builder)
        report = build_report(
            family=args.family,
            base_model_path=str(base_model_path),
            base_version_label=base_version_label,
            new_model_path=str(new_path),
            new_version_label=new_version_label,
            base_dataset_version=args.base_dataset,
            new_dataset_version=args.dataset_version,
            delta=delta.as_dict(),
            class_stats=class_stats.as_dict(),
            replay_ratio=replay_ratio,
            replay_samples=replay_used,
            incremental_samples=len(new_train),
            train_seconds=train_seconds,
            scopes_v1=scopes_v1,
            scopes_v2=scopes_v2,
            extra={"random_seed": args.seed, "partial_fit_epochs": args.epochs},
        )
        out = write_v1_vs_v2(report)
        print(f"[REPORT] {out['json']}")
        print(f"         {out['csv']}")

        print("\nPer-scope F1 (v1 -> v2):")
        for scope in scopes_v2:
            f1_v1 = scopes_v1.get(scope, {}).get("f1")
            f1_v2 = scopes_v2.get(scope, {}).get("f1")
            print(
                f"  {scope:<16} {f1_v1 if f1_v1 is not None else 'N/A':>8} "
                f"-> {f1_v2 if f1_v2 is not None else 'N/A':>8}"
            )
    finally:
        if conn is not None:
            conn.close()

    print("\n[OK] incremental training finished.")


if __name__ == "__main__":
    main()
