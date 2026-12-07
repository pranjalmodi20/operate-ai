import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from uuid import UUID

from pydantic import AwareDatetime, TypeAdapter
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ml.training import InsufficientHistory, dataset, train


def main() -> int:
    parser = argparse.ArgumentParser(description="Train a task delay model for one workspace.")
    parser.add_argument("--workspace", type=UUID, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--as-of", help="Optional ISO 8601 cutoff including an offset.")
    args = parser.parse_args()
    url = os.environ.get("PREDICTION_TRAINING_DATABASE_URL")
    if not url:
        parser.error("Set PREDICTION_TRAINING_DATABASE_URL to the restricted training login.")
    engine = create_engine(
        url,
        hide_parameters=True,
        isolation_level="REPEATABLE READ",
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=60000"},
    )
    try:
        with Session(engine) as db, db.begin():
            db.execute(text("SET TRANSACTION READ ONLY"))
            if db.scalar(text("SELECT current_user")) != "operate_prediction_trainer":
                parser.error("Use the operate_prediction_trainer database role.")
            now = db.scalar(select(func.statement_timestamp()))
            as_of = parse_as_of(args.as_of) if args.as_of else now
            if as_of > now:
                parser.error("The cutoff cannot be in the future.")
            db.execute(
                text("SELECT set_config('operate.organization_id', :org, true)"),
                {"org": str(args.workspace)},
            )
            rows = dataset(db, args.workspace, as_of)
        result = train(rows, workspace=args.workspace, as_of=as_of, source="workspace_history")
    except InsufficientHistory as error:
        print(json.dumps({"status": "insufficient_history", "message": str(error)}))
        return 2
    except (SQLAlchemyError, ValueError):
        print(json.dumps({"status": "training_failed"}))
        return 1
    finally:
        engine.dispose()
    version = result.artifact.version()
    args.output.mkdir(parents=True, exist_ok=True)
    candidate = args.output / f"candidate-{version}.json"
    payload = result.artifact.model_dump_json(indent=2) + "\n"
    try:
        with candidate.open("x", encoding="utf-8") as stream:
            stream.write(payload)
    except FileExistsError:
        if candidate.read_text(encoding="utf-8") != payload:
            print(json.dumps({"status": "artifact_conflict"}))
            return 1
    print(
        json.dumps(
            {
                "status": "candidate_evaluated",
                "as_of": as_of.isoformat(),
                "version": version,
                "family": result.artifact.estimator.family,
                "eligible": result.artifact.eligible(),
                "dataset_hash": result.artifact.dataset_hash,
                "stages": [stage.model_dump() for stage in result.artifact.stages],
                "held_out": {
                    name: metrics.model_dump() for name, metrics in result.test_metrics.items()
                },
            },
            indent=2,
        )
    )
    return 0


def parse_as_of(value: str) -> datetime:
    return TypeAdapter(AwareDatetime).validate_python(value)


if __name__ == "__main__":
    raise SystemExit(main())
