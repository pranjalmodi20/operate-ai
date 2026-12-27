from typing import Annotated

from fastapi import APIRouter, Query

from app.api.auth import Database
from app.api.organizations import ReadScope
from app.domain.identity import IdentityError
from app.domain.search import search_workspace

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/search", tags=["Workspace search"])


@router.get("")
def search(db: Database, scope: ReadScope, q: Annotated[str, Query(min_length=2, max_length=120)]):
    term = q.strip()
    if len(term) < 2 or "\x00" in term:
        raise IdentityError(422, "invalid_search", "Enter at least two valid search characters.")
    return search_workspace(db, scope, term)
