"""Train a separate landslide screening model from satellite/terrain CSVs.

The model uses only features shared by both input datasets. Coordinates are
used to create a spatial holdout, not as model inputs.
"""

import argparse
import hashlib
import json
import os

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from ml.scripts.common import MODELS_DIR, RANDOM_STATE

MODEL_PATH = os.path.join(MODELS_DIR, "satellite_landslide_model.pkl")
METRICS_PATH = os.path.join(MODELS_DIR, "satellite_model_metrics.json")
TARGET_COLUMN = "Decision"
SPATIAL_BLOCK_DEGREES = 0.02
MAX_ROWS_PER_CLASS_STATE_SPLIT = 100_000
CHUNK_SIZE = 50_000
EXCLUDED_FEATURES = {"latitude", "longitude", TARGET_COLUMN}


def shared_features(first_columns, second_columns):
    """Keep ordered numeric candidates present in both state datasets."""
    second = set(second_columns)
    return [
        column
        for column in first_columns
        if column in second and column not in EXCLUDED_FEATURES
    ]


def spatial_block_codes(latitude, longitude):
    """Encode coordinate blocks without using the exact coordinates as features."""
    latitude_blocks = np.floor(
        np.asarray(latitude, dtype=float) / SPATIAL_BLOCK_DEGREES
    ).astype(np.int64)
    longitude_blocks = np.floor(
        np.asarray(longitude, dtype=float) / SPATIAL_BLOCK_DEGREES
    ).astype(np.int64)
    return latitude_blocks * 1_000_000 + longitude_blocks


def select_holdout_blocks(source, block_codes):
    """Select a deterministic 20% of unique blocks, keeping train blocks too."""
    unique_codes = sorted(set(int(code) for code in block_codes))
    if len(unique_codes) < 2:
        raise ValueError(
            f"{source} has fewer than two spatial blocks; "
            "a spatial holdout cannot be created."
        )
    ordered_codes = sorted(
        unique_codes,
        key=lambda code: hashlib.sha256(
            f"{source}:{code}".encode("utf-8")
        ).digest(),
    )
    holdout_count = min(max(1, round(len(ordered_codes) * 0.2)), len(ordered_codes) - 1)
    return set(ordered_codes[:holdout_count])


def _find_source_holdout_blocks(source, path, chunk_size):
    block_codes = set()
    for chunk in pd.read_csv(
        path, usecols=["latitude", "longitude"], chunksize=chunk_size
    ):
        coordinates = chunk[["latitude", "longitude"]].apply(
            pd.to_numeric, errors="coerce"
        )
        values = coordinates.to_numpy(dtype=np.float64)
        valid = np.isfinite(values).all(axis=1)
        valid &= coordinates["latitude"].between(-90, 90).to_numpy()
        valid &= coordinates["longitude"].between(-180, 180).to_numpy()
        if valid.any():
            block_codes.update(
                spatial_block_codes(
                    coordinates.loc[valid, "latitude"],
                    coordinates.loc[valid, "longitude"],
                ).tolist()
            )
    return select_holdout_blocks(source, block_codes)


def spatial_holdout_mask(latitude, longitude, holdout_blocks):
    codes = spatial_block_codes(latitude, longitude)
    return np.isin(codes, list(holdout_blocks))


def _read_columns(path):
    return list(pd.read_csv(path, nrows=0).columns)


def _balanced_sample_weights(target):
    counts = target.value_counts()
    if len(counts) != 2:
        raise ValueError("Both Decision classes (0 and 1) are required.")
    total = len(target)
    return target.map(
        {label: total / (2 * count) for label, count in counts.items()}
    ).to_numpy(dtype=np.float64)


def _validation_metrics(target, probabilities):
    predictions = (probabilities >= 0.5).astype(int)
    true_negative, false_positive, false_negative, true_positive = (
        confusion_matrix(target, predictions, labels=[0, 1]).ravel()
    )
    return {
        "rows": int(len(target)),
        "class_counts": {
            str(label): int(count)
            for label, count in target.value_counts().sort_index().items()
        },
        "roc_auc": float(roc_auc_score(target, probabilities)),
        "average_precision": float(average_precision_score(target, probabilities)),
        "brier_score": float(brier_score_loss(target, probabilities)),
        "threshold": 0.5,
        "accuracy": float(accuracy_score(target, predictions)),
        "balanced_accuracy": float(balanced_accuracy_score(target, predictions)),
        "precision": float(precision_score(target, predictions, zero_division=0)),
        "recall": float(recall_score(target, predictions, zero_division=0)),
        "f1": float(f1_score(target, predictions, zero_division=0)),
        "confusion_matrix": {
            "true_negative": int(true_negative),
            "false_positive": int(false_positive),
            "false_negative": int(false_negative),
            "true_positive": int(true_positive),
        },
    }


def _load_spatial_samples(sources, features, max_rows_per_stratum, chunk_size):
    rng = np.random.default_rng(RANDOM_STATE)
    reservoirs = {}
    holdout_parts = []
    source_stats = {}
    use_columns = ["latitude", "longitude", TARGET_COLUMN, *features]
    holdout_blocks = {
        source: _find_source_holdout_blocks(source, path, chunk_size)
        for source, path in sources.items()
    }

    for source, path in sources.items():
        if not os.path.isfile(path):
            raise FileNotFoundError(f"{source} dataset not found: {path}")
        source_stats[source] = {
            "rows_seen": 0,
            "eligible_rows": 0,
            "excluded_rows": 0,
            "rows_with_missing_features": 0,
            "missing_feature_cells": 0,
            "eligible_class_counts": {"0": 0, "1": 0},
            "spatial_holdout_class_counts": {"0": 0, "1": 0},
        }

        for chunk in pd.read_csv(
            path,
            usecols=use_columns,
            chunksize=chunk_size,
            low_memory=False,
        ):
            stats = source_stats[source]
            stats["rows_seen"] += len(chunk)
            for column in use_columns:
                chunk[column] = pd.to_numeric(chunk[column], errors="coerce")

            coordinates = chunk[["latitude", "longitude"]].to_numpy(
                dtype=np.float64
            )
            target_values = chunk[TARGET_COLUMN].to_numpy(dtype=np.float64)
            feature_values = chunk[features].to_numpy(dtype=np.float64)
            valid = np.isfinite(coordinates).all(axis=1)
            valid &= np.isfinite(target_values)
            valid &= ~np.isinf(feature_values).any(axis=1)
            valid &= chunk[TARGET_COLUMN].isin([0, 1]).to_numpy()
            valid &= chunk["latitude"].between(-90, 90).to_numpy()
            valid &= chunk["longitude"].between(-180, 180).to_numpy()
            stats["excluded_rows"] += int((~valid).sum())
            clean = chunk.loc[valid].copy()
            if clean.empty:
                continue

            clean[TARGET_COLUMN] = clean[TARGET_COLUMN].astype(int)
            stats["eligible_rows"] += len(clean)
            clean["source"] = source
            clean_feature_values = clean[features].to_numpy(dtype=np.float64)
            missing_features = np.isnan(clean_feature_values)
            stats["rows_with_missing_features"] += int(
                missing_features.any(axis=1).sum()
            )
            stats["missing_feature_cells"] += int(missing_features.sum())
            holdout = spatial_holdout_mask(
                clean["latitude"], clean["longitude"], holdout_blocks[source]
            )
            clean["_holdout"] = holdout

            for label in (0, 1):
                label_rows = clean.loc[clean[TARGET_COLUMN] == label]
                stats["eligible_class_counts"][str(label)] += len(label_rows)
                stats["spatial_holdout_class_counts"][str(label)] += int(
                    label_rows["_holdout"].sum()
                )
                for is_holdout in (False, True):
                    candidates = label_rows.loc[
                        label_rows["_holdout"] == is_holdout
                    ].copy()
                    if candidates.empty:
                        continue

                    if is_holdout:
                        holdout_parts.append(candidates)
                        continue

                    key = (source, label, is_holdout)
                    candidates["_sample_key"] = rng.random(len(candidates))
                    existing = reservoirs.get(key)
                    if existing is not None:
                        candidates = pd.concat(
                            [existing, candidates], ignore_index=True
                        )
                    if len(candidates) > max_rows_per_stratum:
                        candidates = candidates.nsmallest(
                            max_rows_per_stratum, "_sample_key"
                        )
                    reservoirs[key] = candidates

    training = pd.concat(reservoirs.values(), ignore_index=True)
    holdout = pd.concat(holdout_parts, ignore_index=True)
    training["_split"] = "train"
    holdout["_split"] = "holdout"
    sampled = pd.concat([training, holdout], ignore_index=True)
    sampled = sampled.drop(columns=["_holdout", "_sample_key"], errors="ignore")
    return sampled, source_stats


def _new_estimator():
    return HistGradientBoostingClassifier(
        learning_rate=0.08,
        max_iter=160,
        max_leaf_nodes=31,
        min_samples_leaf=30,
        l2_regularization=1.0,
        random_state=RANDOM_STATE,
    )


def train(sources, model_path=MODEL_PATH, metrics_path=METRICS_PATH,
          max_rows_per_stratum=MAX_ROWS_PER_CLASS_STATE_SPLIT,
          chunk_size=CHUNK_SIZE):
    for path in sources.values():
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Dataset not found: {path}")

    first_columns = _read_columns(sources["Karnataka"])
    second_columns = _read_columns(sources["Maharashtra"])
    required = {"latitude", "longitude", TARGET_COLUMN}
    if not required.issubset(first_columns) or not required.issubset(second_columns):
        raise ValueError(
            "Each dataset must contain latitude, longitude, and Decision columns."
        )
    features = shared_features(first_columns, second_columns)
    if not features:
        raise ValueError("The datasets have no shared model feature columns.")

    data, source_stats = _load_spatial_samples(
        sources, features, max_rows_per_stratum, chunk_size
    )
    training = data.loc[data["_split"] == "train"].reset_index(drop=True)
    holdout = data.loc[data["_split"] == "holdout"].reset_index(drop=True)
    for name, partition in (("training", training), ("spatial holdout", holdout)):
        if partition[TARGET_COLUMN].nunique() != 2:
            raise ValueError(
                f"The {name} partition must include both Decision classes."
            )

    estimator = _new_estimator()
    estimator.fit(
        training[features],
        training[TARGET_COLUMN],
        sample_weight=_balanced_sample_weights(training[TARGET_COLUMN]),
    )
    holdout_probabilities = estimator.predict_proba(holdout[features])[:, 1]
    per_source_validation = {}
    for source in sources:
        source_rows = holdout["source"] == source
        source_target = holdout.loc[source_rows, TARGET_COLUMN]
        if source_target.nunique() != 2:
            raise ValueError(
                f"The {source} spatial holdout must include both Decision classes."
            )
        per_source_validation[source] = _validation_metrics(
            source_target,
            holdout_probabilities[source_rows.to_numpy()],
        )
    metrics = _validation_metrics(
        holdout[TARGET_COLUMN], holdout_probabilities
    )

    result = {
        "model_type": "HistGradientBoostingClassifier",
        "target_column": TARGET_COLUMN,
        "positive_class": 1,
        "input_features": features,
        "feature_count": len(features),
        "source_files": {name: os.path.basename(path) for name, path in sources.items()},
        "source_data": source_stats,
        "sampling": {
            "method": (
                "uniform reservoir sampling of training rows per source/class; "
                "all spatial holdout rows retained for evaluation"
            ),
            "max_rows_per_source_class_training_group": max_rows_per_stratum,
            "sampled_training_rows": int(len(training)),
            "training_rows": int(len(training)),
            "spatial_holdout_rows": int(len(holdout)),
        },
        "validation": {
            "method": (
                "20% deterministic holdout of 0.02-degree coordinate blocks per source; "
                "coordinates are excluded from model features"
            ),
            **metrics,
            "per_source": per_source_validation,
        },
        "score_semantics": (
            "satellite/terrain screening score; not a calibrated event probability"
        ),
    }
    artifact = {
        "model": estimator,
        "features": features,
        "target_column": TARGET_COLUMN,
        "model_type": result["model_type"],
        "version": "1.0-satellite-terrain",
        "score_semantics": result["score_semantics"],
        "validation": result["validation"],
        "source_files": result["source_files"],
    }

    os.makedirs(os.path.dirname(os.path.abspath(model_path)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(metrics_path)), exist_ok=True)
    joblib.dump(artifact, model_path)
    with open(metrics_path, "w", encoding="utf-8") as metrics_file:
        json.dump(result, metrics_file, indent=2)
    print(json.dumps(result, indent=2))
    print(f"\nWrote model: {os.path.abspath(model_path)}")
    print(f"Wrote metrics: {os.path.abspath(metrics_path)}")
    return result


def main():
    parser = argparse.ArgumentParser(
        description="Train the separate satellite/terrain landslide model."
    )
    parser.add_argument("--karnataka", required=True, help="Karnataka dataset.csv")
    parser.add_argument(
        "--maharashtra", required=True, help="Maharashtra dataset.csv"
    )
    parser.add_argument(
        "--max-rows-per-stratum",
        type=int,
        default=MAX_ROWS_PER_CLASS_STATE_SPLIT,
        help="Sampling cap for each source/class/train-or-holdout group.",
    )
    parser.add_argument("--chunk-size", type=int, default=CHUNK_SIZE)
    parser.add_argument("--model-output", default=MODEL_PATH)
    parser.add_argument("--metrics-output", default=METRICS_PATH)
    arguments = parser.parse_args()
    if arguments.max_rows_per_stratum < 1 or arguments.chunk_size < 1:
        parser.error("Sampling cap and chunk size must be positive integers.")

    train(
        {
            "Karnataka": arguments.karnataka,
            "Maharashtra": arguments.maharashtra,
        },
        model_path=arguments.model_output,
        metrics_path=arguments.metrics_output,
        max_rows_per_stratum=arguments.max_rows_per_stratum,
        chunk_size=arguments.chunk_size,
    )


if __name__ == "__main__":
    main()
