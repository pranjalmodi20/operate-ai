# Task delay prediction

In **AI Insights**, choose a project and open **Task delay predictions**. The panel covers open tasks due on the current workspace date or during the following seven calendar days. It shows the calculation time and the applicable schedule risk signals, including when the workspace has only rule-based results. Workspaces with a qualified model also see a probability with supporting factors. Completed tasks, archived projects, past deadlines, and tasks without an in-window deadline have no estimate.

## Target and feature history

The binary target is whether an open task is still unfinished at the deadline recorded when its features were captured. A task’s cutoff is midnight at the start of the day after its due date in the workspace time zone used at capture. A completion before that cutoff counts as on time if the task remains done at cutoff. A late completion, a task reopened before cutoff, and a task still open at cutoff count as misses. A deletion before cutoff censors the example. Subsequent deadline and time-zone edits leave the stored cutoff in place. Explicit task deletion with cascading purges removes the corresponding history.

The daily Celery collection uses a consistent PostgreSQL read snapshot. It records typed numeric features, the UTC observation timestamp, the frozen cutoff, and a separate rule flag. Features include effort and its missing flag, hours remaining, priority, progress, subtask and prerequisite counts, unfinished prerequisites, the busiest assigned person's other open work in that project, and the count of recorded status changes before capture. Complexity is represented by the count of subtasks. Individual completion and delay rates, names, text, and cross-project workloads are excluded. The baseline flags existing dependency-blocked, overdue, negative-slack and tight-slack signals where applicable.

Status changes and soft deletions generate outcome events immediately before the writing transaction commits. Training derives labels from those events before the frozen cutoff and only accepts examples after a 24-hour maturity window. Current task fields never reconstruct earlier feature values. Existing projects start collecting forward from the migration. Task activity before the migration is absent from the status-change feature. The pipeline uses the earliest eligible observation for each task, so a task appears in a single split. Later uses inside the horizon may have different lead times from that first observation.

## Training and evaluation

1. Apply `alembic upgrade head`, keep the existing Redis, Celery worker and Beat active, and grant the permissions below. Collection uses the existing intelligence worker and runs independently of proactive project monitoring preferences.
2. On a trusted training host, install the pinned offline packages with `python -m pip install -r requirements.txt -r requirements-ml.txt` from `backend/`. Set `PREDICTION_TRAINING_DATABASE_URL` to the dedicated credentials supplied through the deployment secret store.
3. Run `python -m app.ml.train_cli --workspace WORKSPACE_UUID --output /path/to/private/candidates`. Use `--as-of` with an ISO 8601 offset for a fixed cutoff. The CLI reads one workspace from PostgreSQL and prints candidate metrics, the cutoff, dataset hash, stage sizes, and version. It exits with `insufficient_history` when the sample cannot support evaluation.

Candidates include standardized Logistic Regression, Random Forest, and Gradient Boosting. The pipeline keeps up to the latest 50,000 mature tasks. Chronological stages allocate roughly 50% to training, 15% to model and hyperparameter selection, 15% to sigmoid calibration and threshold selection, and 20% to a held-out test before purging. A stage excludes any example whose label would become observable after the next stage starts. Preprocessing fits on training only. The pipeline compares held-out precision, recall, F1, average precision (PR-AUC), ROC-AUC and Brier score across trained models and existing binary rules. The rule Brier score uses binary flags as scores for the comparator. The prediction API returns a probability only for a qualified model.

The initial minimum sizes after purging are 100 training, 25 selection, 25 calibration, and 40 held-out tasks. Each class needs at least 20, 5, 5, and 10 examples respectively in those stages. A candidate needs a positive calibration slope, at least 0.02 absolute PR-AUC improvement over the binary rule baseline, and a lower held-out Brier score. These are initial deployment gates. Evaluate real-world precision and recall against operational goals and check project and lead-time slices before approving promotion. Reassess model quality when task practices, forecast inputs, or observed class balance change.

**Evaluation status.** No mature real historical dataset or live predictive accuracy was established for Phase 16. Synthetic data exercised chronological splits, calibration, metrics, artifact comparisons and serving checks. It was confined to tests and is ineligible for deployment. The rule-based system is the operational default.

## Deployment and permissions

Promote an eligible version only after evaluation review. Copy the approved, content-addressed candidate to `WORKSPACE_UUID.json` in a private, operator-managed directory, using an atomic rename. Configure `PREDICTION_MODEL_DIRECTORY` on API replicas with read-only access. The candidate is bounded, typed JSON and contains no executable model objects or raw task records. Serving checks the workspace, feature schema, provenance and evaluation gates. Removing the deployed file rolls back to the rule baseline. API model versions are hashes of the immutable artifact contents.

```sql
GRANT SELECT ON prediction_schedule TO operate_intelligence_worker;
GRANT UPDATE (next_at) ON prediction_schedule TO operate_intelligence_worker;
GRANT SELECT, INSERT ON prediction_snapshots TO operate_intelligence_worker;
GRANT SELECT ON prediction_outcomes, subtasks TO operate_intelligence_worker;
GRANT SELECT ON prediction_outcomes TO operate_api;

CREATE ROLE operate_prediction_trainer LOGIN NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO operate_prediction_trainer;
GRANT SELECT ON prediction_snapshots, prediction_outcomes TO operate_prediction_trainer;
```

`operate_api` stands for the configured API login. The training role is for a trusted offline operator and should be unavailable to the application. Its transaction binds one workspace before reading history. The database migration account must bypass row-level security during the existing-project schedule seed. Prediction responses contain the model version, calculation time, and up to three supported factors. Factors describe how the score changes when one feature is replaced by a representative training value. They cannot establish cause or employee performance. Predictions grant no project write capability. Sensitive corrective actions follow the existing approval policy. [Human-in-the-loop policy](HITL_POLICY.md)

See the official documentation for [ensemble estimators](https://scikit-learn.org/stable/modules/ensemble) and [probability calibration](https://scikit-learn.org/stable/modules/calibration.html).
