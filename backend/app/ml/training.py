"""Offline task delay training. This module is not loaded by web workers."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import product
from typing import Literal
from uuid import UUID

import numpy as np
import sklearn
from pydantic import AwareDatetime, model_validator
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select, true
from sqlalchemy.dialects.postgresql import distinct_on

from app.domain.predictions import FEATURE_VERSION, Features
from app.ml.artifacts import (
    MIN_STAGE_CLASS_COUNTS,
    MIN_STAGE_SIZES,
    Artifact,
    DataModel,
    Estimator,
    Metrics,
    Node,
    Stage,
    logit,
    raw_probability,
)
from app.persistence.predictions import PredictionOutcome, PredictionSnapshot

SEED = 168
LABEL_DELAY = timedelta(days=1)
MAX_ROWS = 50_000
SOURCES = Literal["workspace_history", "synthetic"]


class InsufficientHistory(ValueError):
    pass


class Sample(DataModel):
    task_id: UUID
    captured_at: AwareDatetime
    deadline_at: AwareDatetime
    features: Features
    rule_flag: bool
    missed: Literal[0, 1]

    @model_validator(mode="after")
    def validate_window(self):
        hours = (self.deadline_at - self.captured_at).total_seconds() / 3600
        if hours <= 0 or abs(self.features.remaining_hours - hours) > 0.001:
            raise ValueError("Feature horizon does not match the frozen deadline.")
        return self

    @property
    def known_at(self):
        return self.deadline_at + LABEL_DELAY


def dataset(db, workspace: UUID, as_of: datetime) -> list[Sample]:
    s, outcome = PredictionSnapshot, PredictionOutcome
    first = (
        select(s)
        .where(
            s.organization_id == workspace,
            s.feature_version == FEATURE_VERSION,
            s.captured_at <= as_of,
        )
        .ext(distinct_on(s.task_id))
        .order_by(s.task_id, s.captured_at, s.day)
        .subquery()
    )
    future_status = (
        select(outcome.status)
        .where(
            outcome.organization_id == first.c.organization_id,
            outcome.project_id == first.c.project_id,
            outcome.task_id == first.c.task_id,
            outcome.observed_at >= first.c.captured_at,
            outcome.observed_at < first.c.deadline_at,
            outcome.status.is_not(None),
        )
        .order_by(outcome.observed_at.desc(), outcome.id.desc())
        .limit(1)
        .lateral()
    )
    deleted = (
        select(outcome.id)
        .where(
            outcome.organization_id == first.c.organization_id,
            outcome.project_id == first.c.project_id,
            outcome.task_id == first.c.task_id,
            outcome.observed_at >= first.c.captured_at,
            outcome.observed_at < first.c.deadline_at,
            outcome.deleted.is_(True),
        )
        .exists()
    )
    query = (
        select(
            first.c.task_id,
            first.c.captured_at,
            first.c.deadline_at,
            first.c.features,
            first.c.rule_flag,
            future_status.c.status,
        )
        .select_from(first.outerjoin(future_status, true()))
        .where(~deleted, first.c.deadline_at <= as_of - LABEL_DELAY)
        .order_by(first.c.captured_at.desc(), first.c.task_id)
        .limit(MAX_ROWS)
    )
    return [
        Sample(
            task_id=id,
            captured_at=captured,
            deadline_at=deadline,
            features=features,
            rule_flag=rule,
            missed=int(status != "done"),
        )
        for id, captured, deadline, features, rule, status in db.execute(query)
    ]


def split(samples: list[Sample], as_of: datetime) -> tuple[list[Sample], ...]:
    ordered = sorted(samples, key=lambda row: (row.captured_at, row.task_id))
    if len({row.task_id for row in ordered}) != len(ordered):
        raise ValueError("Only one sample per task is allowed.")
    if any(row.known_at > as_of for row in ordered):
        raise ValueError("The dataset contains outcomes not yet observable.")
    if len(ordered) < sum(MIN_STAGE_SIZES):
        raise InsufficientHistory("More mature labeled tasks are required.")
    cuts = [ordered[int(len(ordered) * fraction)].captured_at for fraction in (0.5, 0.65, 0.8)]
    groups = (
        [row for row in ordered if row.captured_at < cuts[0] and row.known_at < cuts[0]],
        [row for row in ordered if cuts[0] <= row.captured_at < cuts[1] and row.known_at < cuts[1]],
        [row for row in ordered if cuts[1] <= row.captured_at < cuts[2] and row.known_at < cuts[2]],
        [row for row in ordered if row.captured_at >= cuts[2]],
    )
    for group, minimum, classes in zip(
        groups, MIN_STAGE_SIZES, MIN_STAGE_CLASS_COUNTS, strict=True
    ):
        positives = sum(row.missed for row in group)
        if len(group) < minimum or min(positives, len(group) - positives) < classes:
            raise InsufficientHistory("A chronological stage lacks enough tasks or both classes.")
    return groups


def arrays(rows):
    return np.array([row.features.vector() for row in rows]), np.array([row.missed for row in rows])


def models():
    yield (
        "logistic",
        [
            make_pipeline(
                StandardScaler(), LogisticRegression(C=c, max_iter=2000, random_state=SEED)
            )
            for c in (0.1, 1.0, 10.0)
        ],
    )
    yield (
        "forest",
        [
            RandomForestClassifier(
                n_estimators=64, max_depth=depth, min_samples_leaf=leaf, random_state=SEED, n_jobs=1
            )
            for depth, leaf in product((3, 5), (3, 8))
        ],
    )
    yield (
        "boosting",
        [
            GradientBoostingClassifier(
                n_estimators=64, max_depth=depth, learning_rate=rate, random_state=SEED
            )
            for depth, rate in product((2, 3), (0.05, 0.1))
        ],
    )


def nodes(tree, family):
    result = []
    for index in range(tree.node_count):
        left, right = tree.children_left[index], tree.children_right[index]
        if left >= 0:
            result.append(
                Node(
                    feature=int(tree.feature[index]),
                    value=float(tree.threshold[index]),
                    left=int(left),
                    right=int(right),
                )
            )
        else:
            values = tree.value[index, 0]
            value = values[1] / values.sum() if family == "forest" else values[0]
            result.append(Node(feature=-1, value=float(value)))
    return result


def serialize(model, family):
    if family == "logistic":
        scaler, logistic = model.steps[0][1], model.steps[1][1]
        weights = logistic.coef_[0] / scaler.scale_
        return Estimator(
            family=family,
            weights=weights.tolist(),
            intercept=float(logistic.intercept_[0] - np.dot(weights, scaler.mean_)),
        )
    if family == "forest":
        return Estimator(
            family=family, trees=[nodes(tree.tree_, family) for tree in model.estimators_]
        )
    prior = float(model.init_.class_prior_[1])
    return Estimator(
        family=family,
        intercept=float(np.log(prior / (1 - prior))),
        learning_rate=model.learning_rate,
        trees=[nodes(tree.tree_, family) for tree in model.estimators_[:, 0]],
    )


def evaluate(labels, probabilities, threshold):
    predicted = probabilities >= threshold
    return Metrics(
        precision=precision_score(labels, predicted, zero_division=0),
        recall=recall_score(labels, predicted, zero_division=0),
        f1=f1_score(labels, predicted, zero_division=0),
        pr_auc=average_precision_score(labels, probabilities),
        roc_auc=roc_auc_score(labels, probabilities),
        brier=brier_score_loss(labels, probabilities),
    )


def calibrator_inputs(model, x):
    return np.array([[logit(p)] for p in model.predict_proba(x)[:, 1]])


@dataclass(frozen=True)
class TrainingResult:
    artifact: Artifact
    test_metrics: dict[str, Metrics]


def train(samples: list[Sample], *, workspace: UUID, as_of: datetime, source: SOURCES):
    learning, selection, calibration, test = split(samples, as_of)
    x_train, y_train = arrays(learning)
    x_select, y_select = arrays(selection)
    x_cal, y_cal = arrays(calibration)
    x_test, y_test = arrays(test)
    # Decide the family and hyperparameters using selection data only.
    winners = {}
    for family, candidates in models():
        scored = []
        for model in candidates:
            model.fit(x_train, y_train)
            score = average_precision_score(y_select, model.predict_proba(x_select)[:, 1])
            scored.append((score, model))
        winners[family] = max(scored, key=lambda entry: entry[0])
    chosen = max(winners, key=lambda family: winners[family][0])
    rules = evaluate(y_test, np.array([int(item.rule_flag) for item in test]), 0.5)
    metrics = {"rules": rules}
    for family, (_, model) in winners.items():
        cal_x = calibrator_inputs(model, x_cal)
        calibrator = LogisticRegression(C=1.0, max_iter=2000, random_state=SEED).fit(cal_x, y_cal)
        cal_scores = calibrator.predict_proba(cal_x)[:, 1]
        threshold = max(
            (i / 20 for i in range(1, 20)),
            key=lambda threshold: f1_score(y_cal, cal_scores >= threshold, zero_division=0),
        )
        test_scores = calibrator.predict_proba(calibrator_inputs(model, x_test))[:, 1]
        metrics[family] = evaluate(y_test, test_scores, threshold)
        encoded = serialize(model, family)
        exported = np.array([raw_probability(encoded, row.tolist()) for row in x_test])
        if not np.allclose(exported, model.predict_proba(x_test)[:, 1], atol=1e-8, rtol=1e-7):
            raise ValueError("Exported estimator does not match its training implementation.")
        if family == chosen:
            artifact_model, artifact_calibrator, artifact_threshold = encoded, calibrator, threshold
    # A real training row nearest the median avoids impossible explanatory reference combinations.
    median = np.median(x_train, axis=0)
    scales = np.maximum(np.ptp(x_train, axis=0), 1)
    representative = int(np.abs((x_train - median) / scales).sum(axis=1).argmin())
    ordered = sorted(samples, key=lambda row: (row.captured_at, row.task_id))
    digest = hashlib.sha256()
    for row in ordered:
        digest.update(json.dumps(row.model_dump(mode="json"), sort_keys=True).encode())
        digest.update(b"\n")
    artifact = Artifact(
        feature_version=FEATURE_VERSION,
        workspace_id=workspace,
        source=source,
        dataset_hash=digest.hexdigest(),
        sklearn_version=sklearn.__version__,
        stages=tuple(
            Stage(count=len(part), positives=sum(item.missed for item in part))
            for part in (learning, selection, calibration, test)
        ),
        estimator=artifact_model,
        reference=learning[representative].features,
        calibration_slope=float(artifact_calibrator.coef_[0, 0]),
        calibration_intercept=float(artifact_calibrator.intercept_[0]),
        classification_threshold=artifact_threshold,
        test=metrics[chosen],
        rules=rules,
    )
    return TrainingResult(artifact, metrics)
