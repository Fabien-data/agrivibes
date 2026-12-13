"""The agents that answer the farmer know today's date, so they never advise work whose date has passed."""

from datetime import UTC, datetime

from langchain_core.messages import AIMessage

from agrivibe.agents import today
from tests.test_chat import REQUIREMENTS, calls, chat, use_orchestrator


def set_clock(monkeypatch, *utc):
    """Makes it this time, in UTC, as on the server."""
    moment = datetime(*utc, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz)

    monkeypatch.setattr(today, "datetime", Clock)


def test_the_orchestrator_is_told_the_date_in_sri_lanka(client, vector_store, monkeypatch):
    set_clock(monkeypatch, 2026, 12, 11, 20, 0)  # already 01:30 on Saturday 12 December in Sri Lanka
    _, models = use_orchestrator(vector_store, orchestrator=[AIMessage(content="It was due on 16 October.")])

    chat(client, "When is the first top dressing due?")

    assert "Saturday 12 December 2026" in models["orchestrator"].received[0][0].text


def test_the_advisory_agent_is_told_the_date(client, vector_store, monkeypatch):
    set_clock(monkeypatch, 2026, 12, 12, 6, 0)
    _, models = use_orchestrator(
        vector_store,
        orchestrator=[
            calls(("save_requirements", {**REQUIREMENTS, "problem": "fertilise", "timeframe": "now"})),
            calls(("ask_advisory_agent", {"decision": "Should the farmer fertilise now?"})),
        ],
        advisory=[AIMessage(content="Do not: the first top dressing was due on 16 October.")],
    )

    chat(client, "Should I fertilise my Minneriya field now?")

    assert "Saturday 12 December 2026" in models["advisory"].received[0][0].text


def test_the_date_moves_on_without_a_restart(client, vector_store, monkeypatch):
    # The agents are built once, at startup, and the server then runs for weeks.
    _, models = use_orchestrator(vector_store, orchestrator=[AIMessage(content="Hello."), AIMessage(content="Hello.")])

    set_clock(monkeypatch, 2026, 12, 12, 6, 0)
    chat(client, "Hi")
    set_clock(monkeypatch, 2026, 12, 13, 6, 0)
    chat(client, "Hi")

    assert "Sunday 13 December 2026" in models["orchestrator"].received[1][0].text
