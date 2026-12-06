"""Explicit fixture for the Assistant browser journey."""

import json

from meeting_browser_app import create_app as meetings_app

from app.ai.providers import Reply


class AnswerProvider:
    def generate(self, context, **_options):
        content = json.loads(context)
        sources = content["sources"]
        excerpts = [
            {"source": source["source"], "quote": source["text"]}
            for source in sources
            if "aster deployment handbook" in source["text"].casefold()
        ]
        return Reply(json.dumps({"excerpts": excerpts[:1]}), None)


def create_app():
    app = meetings_app()
    app.state.settings.rag_enabled = True
    app.state.rag_provider = AnswerProvider()
    return app
