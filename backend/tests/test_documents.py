import io
import zipfile
from pathlib import Path
from uuid import UUID

import pytest
from pypdf import PdfWriter
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from test_projects import create_project, join
from test_workspaces import BASE, ORIGIN, create, write
from test_workspaces import actors as actors
from test_workspaces import runtime_database as runtime_database

from app.domain import organizations
from app.persistence.document_storage import LocalStore
from app.persistence.documents import DocumentEvent, DocumentJob, DocumentText
from app.workers import documents as worker


@pytest.fixture
def library(actors, tmp_path):
    clients, accounts, _, admin, runtime = actors
    owner, member, outsider = (
        clients[name] for name in ("Alpha owner", "New member", "Beta owner")
    )
    root = tmp_path / "private"
    owner.app.state.settings.document_local_path = str(root)
    workspace = create(owner, "Document tests")
    other = create(outsider, "Isolated documents")
    member_id = join(owner, workspace, accounts["New member"], member)
    return {
        "owner": owner,
        "member": member,
        "outsider": outsider,
        "workspace": workspace,
        "base": f"{BASE}/{workspace['id']}/documents",
        "other": other,
        "member_id": member_id,
        "admin": admin,
        "store": LocalStore(root),
        "runtime": runtime,
        "person": accounts["New member"],
    }


def upload(client, path, filename, data, **parameters):
    csrf = client.get("/api/v1/auth/csrf", headers={"Origin": ORIGIN}).json()["csrf_token"]
    return client.post(
        path,
        content=data,
        params={"filename": filename, **parameters},
        headers={
            "Origin": ORIGIN,
            "X-CSRF-Token": csrf,
            "Content-Type": "application/octet-stream",
        },
    )


def test_invalid_files_and_missing_csrf(library):
    owner, base = library["owner"], library["base"]
    for filename, blob in (
        ("../secret.txt", b"example"),
        ("folder\\secret.txt", b"example"),
        ("bad.svg", b"example"),
        ("wrong.pdf", b"not a PDF"),
        ("bad.docx", b"not a zip"),
        ("fake.txt", b"\x00"),
        ("empty.md", b""),
        ("binary.md", b"\xff"),
    ):
        result = upload(owner, base, filename, blob)
        assert result.status_code == 422, (filename, result.json())
    assert upload(owner, base, "huge.txt", b"x" * (10 * 1024 * 1024 + 1)).status_code == 413
    assert owner.post(base, content=b"sample", params={"filename": "test.txt"}).status_code == 403
    assert owner.get(base).json()["items"] == []


def test_document_permissions_project_scope_and_tenant_boundaries(library):
    owner, member, outsider = (library[name] for name in ("owner", "member", "outsider"))
    base, workspace = library["base"], library["workspace"]
    project = create_project(owner, f"{BASE}/{workspace['id']}/projects")
    project_path = f"{BASE}/{workspace['id']}/projects/{project['id']}"
    result = upload(
        owner, base, "private.txt", b"scoped text", project_id=project["id"], restricted="true"
    )
    assert result.status_code == 201, result.json()
    doc = result.json()
    url = f"{base}/{doc['id']}"
    version = doc["latest"]["id"]
    download = f"{url}/versions/{version}/download"
    assert owner.get(download).content == b"scoped text"
    assert owner.get(download).headers["content-disposition"].startswith("attachment;")
    assert member.get(download).status_code == 404
    assert outsider.get(download).status_code == 404
    other_base = f"{BASE}/{library['other']['id']}/documents"
    assert outsider.get(f"{other_base}/{doc['id']}/versions/{version}/download").status_code == 404
    assert owner.get(other_base).status_code == 404
    seat = library["member_id"]
    grant = f"{url}/permissions/{seat}"
    assert write(owner, grant, {"allowed": True}, "PATCH").status_code == 404
    assert (
        write(owner, f"{project_path}/members/{seat}", {"role": "viewer"}, "PATCH").status_code
        == 200
    )
    assert (
        member.get(base, params={"collection": project["id"], "q": "private"}).json()["items"] == []
    )
    with Session(library["runtime"]) as db:
        organizations.identify(db, library["person"])
        organizations.set_scope(db, UUID(workspace["id"]))
        assert db.scalar(text("SELECT count(*) FROM documents")) == 0
        assert db.scalar(text("SELECT count(*) FROM document_versions")) == 0
    assert write(owner, grant, {"allowed": True}, "PATCH").status_code == 204
    assert member.get(download).content == b"scoped text"
    assert member.get(f"{url}/permissions").status_code == 403
    assert upload(member, f"{url}/versions", "new.txt", b"cannot write").status_code == 403
    assert write(owner, f"{project_path}/members/{seat}", method="DELETE").status_code == 204
    assert member.get(download).status_code == 404
    assert member.get(f"{url}/versions/{version}/preview").status_code == 404


def docx():
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/word/document.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Document paragraph</w:t></w:r></w:p></w:body></w:document>",
        )
    return output.getvalue()


def test_processing_version_history_and_deletion(library):
    owner, base, engine, store = (library[name] for name in ("owner", "base", "admin", "store"))
    first = upload(owner, base, "notes.md", b"# Meeting\nOffer <script>content</script>").json()
    doc = first["id"]
    url = f"{base}/{doc}"
    second = upload(owner, f"{url}/versions", "notes.docx", docx()).json()
    pdf = PdfWriter()
    pdf.add_blank_page(width=100, height=100)
    output = io.BytesIO()
    pdf.write(output)
    blank = upload(owner, f"{url}/versions", "blank.pdf", output.getvalue())
    assert blank.status_code == 201, blank.json()
    bad = upload(owner, f"{url}/versions", "broken.pdf", b"%PDF-1.7\ninvalid\n%%EOF")
    assert bad.status_code == 201, bad.json()
    assert worker.drain(engine, store) >= 4
    assert worker.drain(engine, store) == 0
    history = owner.get(url, params={"limit": 1}).json()
    assert history["versions"][0]["status"] == "failed"
    assert history["versions"][0]["error_code"] == "extraction_failed"
    assert (
        owner.get(url, params={"before": history["next_before"]}).json()["versions"][0]["status"]
        == "ready"
    )
    first_version = f"{url}/versions/{first['latest']['id']}"
    second_version = f"{url}/versions/{second['latest']['id']}"
    assert owner.get(first_version + "/preview").json()["sources"][1] == {
        "kind": "line",
        "number": 2,
        "text": "Offer <script>content</script>",
    }
    assert owner.get(second_version + "/preview").json()["sources"][0] == {
        "kind": "paragraph",
        "number": 1,
        "text": "Document paragraph",
    }
    assert owner.get(first_version + "/download").content.startswith(b"# Meeting")
    assert write(owner, url, method="DELETE").status_code == 204
    assert owner.get(first_version + "/download").status_code == 404
    assert owner.get(first_version + "/preview").status_code == 404
    assert not owner.get(base).json()["items"]
    worker.drain(engine, store)
    with Session(engine) as db:
        assert not db.scalars(
            select(DocumentText).where(DocumentText.document_id == UUID(doc))
        ).all()
        jobs = db.scalars(
            select(DocumentJob).where(
                DocumentJob.document_id == UUID(doc),
                DocumentJob.kind == "purge",
            )
        ).all()
        assert len(jobs) == 4 and all(job.state == "complete" for job in jobs)
        events = db.scalars(
            select(DocumentEvent.kind).where(DocumentEvent.document_id == UUID(doc))
        ).all()
        assert events.count("version_uploaded") == 4
        assert events.count("version_ready") == 3
        assert events.count("document_deleted") == 1
    assert not any(path.is_file() for path in Path(store.root).rglob("*"))


def test_worker_scope_and_interrupted_upload(library, monkeypatch):
    from sqlalchemy import event as sqlalchemy_event
    from sqlalchemy import update

    from app.persistence.database import create_database_engine
    from app.persistence.identity import utcnow

    owner, base, admin, store = (library[name] for name in ("owner", "base", "admin", "store"))
    valid = upload(owner, base, "scope.txt", b"Only this text").json()
    with monkeypatch.context() as patch:

        def write_then_fail(self, key, data):
            original(self, key, data)
            raise OSError("synthetic store failure")

        original = LocalStore.put
        patch.setattr(LocalStore, "put", write_then_fail)
        failed = upload(owner, base, "interrupted.txt", b"Pending cleanup")
        assert failed.status_code == 503
    with admin.begin() as conn:
        conn.execute(text("CREATE ROLE operate_document_worker NOLOGIN NOSUPERUSER NOBYPASSRLS"))
        conn.execute(text("GRANT USAGE ON SCHEMA public TO operate_document_worker"))
        conn.execute(text("GRANT SELECT, UPDATE(id) ON documents TO operate_document_worker"))
        conn.execute(
            text(
                "GRANT SELECT ON organization_memberships, project_members, projects, "
                "document_grants TO operate_document_worker"
            )
        )
        conn.execute(
            text(
                "GRANT SELECT, UPDATE ON document_jobs, document_versions "
                "TO operate_document_worker"
            )
        )
        conn.execute(
            text("GRANT SELECT, INSERT, DELETE ON document_text TO operate_document_worker")
        )
        conn.execute(text("GRANT SELECT, INSERT ON document_events TO operate_document_worker"))
        conn.execute(
            update(DocumentJob).where(DocumentJob.state == "staging").values(available_at=utcnow())
        )
    scoped = create_database_engine(admin.url.render_as_string(hide_password=False))

    @sqlalchemy_event.listens_for(scoped, "connect")
    def worker_role(connection, _record):
        with connection.cursor() as cursor:
            cursor.execute("SET ROLE operate_document_worker")
        connection.commit()

    try:
        with Session(scoped) as db:
            assert db.scalar(text("SELECT count(*) FROM document_versions")) == 0
        assert worker.drain(scoped, store) >= 2
        visible = {doc["title"]: doc for doc in owner.get(base).json()["items"]}
        assert visible["interrupted.txt"]["latest"]["error_code"] == "upload_interrupted"
        assert visible["scope.txt"]["latest"]["status"] == "ready"
        assert len([path for path in store.root.rglob("*") if path.is_file()]) == 1
        assert (
            owner.get(f"{base}/{valid['id']}/versions/{valid['latest']['id']}/preview").status_code
            == 200
        )
    finally:
        scoped.dispose()
        with admin.begin() as conn:
            conn.execute(text("DROP OWNED BY operate_document_worker"))
            conn.execute(text("DROP ROLE operate_document_worker"))


def test_s3_adapter_uses_private_object_operations():
    import boto3
    from botocore.response import StreamingBody
    from botocore.stub import Stubber

    from app.persistence.document_storage import S3Store

    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="fixture",
        aws_secret_access_key="fixture",
    )
    store = S3Store(client, "test-private-documents")
    selector = {"Bucket": "test-private-documents", "Key": "documents/fixture"}
    content = b"Private file"
    with Stubber(client) as stub:
        stub.add_response(
            "put_object",
            {},
            selector | {"Body": content, "ContentType": "application/octet-stream"},
        )
        stub.add_response(
            "get_object", {"Body": StreamingBody(io.BytesIO(content), len(content))}, selector
        )
        stub.add_response("delete_object", {}, selector)
        store.put(selector["Key"], content)
        assert store.get(selector["Key"]) == content
        store.delete(selector["Key"])
        stub.assert_no_pending_responses()
