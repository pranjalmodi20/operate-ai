"""Explicit test fixtures for the Meetings browser journey."""

import json

from planner_browser_app import create_app as planner_app
from test_meetings import report

from app.workers import meetings


def create_app():
    app = planner_app()
    app.state.settings.meeting_ai_enabled = True
    app.state.meeting_provider = object()
    return app


def worker():
    from app.workers.celery_app import app

    process = meetings.process_one

    def fixture(engine, settings):
        return process(engine, settings, analyzer=lambda *_: json.dumps(report()))

    meetings.process_one = fixture
    app.worker_main(["worker", "--pool=solo", "--loglevel=WARNING"])
