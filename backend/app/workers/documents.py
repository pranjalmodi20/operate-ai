import json
import subprocess
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

from sqlalchemy import and_, delete, select
from sqlalchemy.orm import Session

from app.core.logging import logger
from app.domain import documents, organizations
from app.persistence.documents import Document, DocumentJob, DocumentText, DocumentVersion
from app.persistence.identity import utcnow

MAX_ATTEMPTS = 5


class ExtractionFailure(Exception):
    pass


def parse(kind, data):
    try:
        output = subprocess.run(
            [sys.executable, "-m", "app.domain.document_extract", kind],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=True,
            cwd=Path(__file__).resolve().parents[2],
            env={"PATH": "/usr/bin:/bin"},
        )
        return json.loads(output.stdout)
    except (subprocess.SubprocessError, ValueError):
        raise ExtractionFailure from None


def apply(db, store, doc, job, version):
    if job.kind == "purge":
        store.delete(version.key)
        db.execute(
            delete(DocumentText).where(
                *documents.match(DocumentText, doc),
                DocumentText.version_id == version.id,
            )
        )
        return
    if doc.deleted_at is not None:
        return
    if job.state == "staging":
        store.delete(version.key)
        version.status = "failed"
        version.error_code = "upload_interrupted"
        return
    blob = store.get(version.key)
    if len(blob) != version.size or sha256(blob).hexdigest() != version.checksum:
        raise ExtractionFailure
    for position, (kind, number, text) in enumerate(parse(version.kind, blob)):
        db.add(
            DocumentText(
                **documents.keys(doc),
                version_id=version.id,
                position=position,
                source_kind=kind,
                source_number=number,
                content=text,
            )
        )
    version.status = "ready"
    documents.event(db, doc, "version_ready", version.id)


def process_next(db, store):
    candidate = db.execute(
        select(Document, DocumentJob)
        .join(DocumentJob, and_(*documents.match(DocumentJob, Document)))
        .where(
            DocumentJob.state.in_(("queued", "staging")),
            DocumentJob.available_at <= utcnow(),
        )
        .order_by(DocumentJob.available_at, DocumentJob.id)
        .limit(1)
        .with_for_update(of=Document, skip_locked=True)
    ).first()
    if candidate is None:
        return False
    doc, job = candidate
    db.refresh(job)
    if job.state not in ("staging", "queued") or job.available_at > utcnow():
        return True
    organizations.set_scope(db, doc.organization_id)
    documents.bind(db, doc.id)
    version = db.scalar(
        select(DocumentVersion).where(
            *documents.match(DocumentVersion, doc),
            DocumentVersion.id == job.version_id,
        )
    )
    job.attempts += 1
    try:
        with db.begin_nested():
            apply(db, store, doc, job, version)
            db.flush()
    except Exception as error:
        malformed = isinstance(error, ExtractionFailure)
        job.error_code = "extraction_failed" if malformed else "document_processing_failed"
        if malformed or job.attempts >= MAX_ATTEMPTS:
            job.state = "failed"
            if job.kind == "extract" and doc.deleted_at is None:
                version.status = "failed"
                version.error_code = job.error_code
        else:
            job.available_at = utcnow() + timedelta(seconds=2**job.attempts)
        logger.warning(
            "document_job_failed",
            extra={"job_id": str(job.id), "attempt": job.attempts, "error_code": job.error_code},
        )
    else:
        job.state = "complete"
        job.error_code = None
    return True


def drain(engine, store, limit=20):
    count = 0
    for _ in range(limit):
        with Session(engine) as db, db.begin():
            if not process_next(db, store):
                break
            count += 1
    return count
