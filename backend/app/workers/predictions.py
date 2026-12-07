from datetime import UTC, datetime, time, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.domain import dependency_graph, predictions
from app.persistence.predictions import PredictionSchedule, PredictionSnapshot
from app.persistence.projects import Project


def collect_one(engine, *, now=None):
    # A single database snapshot supplies every feature, including the dependency and workload data.
    with Session(engine.execution_options(isolation_level="REPEATABLE READ")) as db, db.begin():
        observed = now or db.scalar(select(func.statement_timestamp()))
        row = db.scalar(
            select(PredictionSchedule)
            .where(PredictionSchedule.next_at <= observed)
            .order_by(PredictionSchedule.next_at, PredictionSchedule.project_id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        org, project_id = row.organization_id, row.project_id
        try:
            with db.begin_nested():
                db.execute(
                    text(
                        "SELECT set_config('operate.organization_id', :org, true), "
                        "set_config('operate.project_id', :project, true)"
                    ),
                    {"org": str(org), "project": str(project_id)},
                )
                project = db.get(Project, project_id)
                if (
                    project is not None
                    and project.organization_id == org
                    and not project.archived_at
                ):
                    observations = predictions.observe(db, project, observed)
                    if observations:
                        db.execute(
                            insert(PredictionSnapshot).on_conflict_do_nothing(),
                            [
                                {
                                    "organization_id": org,
                                    "project_id": project_id,
                                    "task_id": item.task_id,
                                    "day": observed.astimezone(UTC).date(),
                                    "captured_at": observed,
                                    "deadline_at": item.deadline_at,
                                    "features": item.features.model_dump(),
                                    "rule_flag": item.rule_flag,
                                    "feature_version": predictions.FEATURE_VERSION,
                                }
                                for item in observations
                            ],
                        )
        except (SQLAlchemyError, dependency_graph.InvalidGraph) as error:
            row.next_at = observed + timedelta(minutes=15)
            logger.warning("prediction_snapshot_failed", extra={"error_type": type(error).__name__})
        else:
            tomorrow = observed.astimezone(UTC).date() + timedelta(days=1)
            row.next_at = datetime.combine(tomorrow, time.min, tzinfo=UTC)
        return True
