"""Explicit browser-test factory. Start against a disposable test database."""

import json
import os

from test_planning import plan_fixture

from app.ai.providers import Reply, Tokens
from app.core.config import Settings
from app.main import create_app as application


class FixtureProvider:
    def generate(self, _context, **_options):
        plan = plan_fixture()
        for item in plan["tasks"]:
            item["assignee_ref"] = None
        return Reply(json.dumps({"questions": [], "plan": plan}), Tokens(200, 300))


def create_app():
    settings = Settings(
        app_env="development",
        auth_secret=None,
        database_url=os.environ["TEST_DATABASE_URL"],
        ai_provider="openai",
        ai_model="test-planner",
    )
    return application(settings, planning_provider=FixtureProvider())
