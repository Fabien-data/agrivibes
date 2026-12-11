"""Ask First (extension case 5): one short question when a needed detail is missing, and only then."""

from langchain_core.messages import AIMessage

from agrivibe.agents.orchestrator.clarify import NEEDS
from tests.test_chat import FIELD_STATE, MINNERIYA, REQUIREMENTS, calls, chat, use_orchestrator

SPECIALISTS = ["weather", "farm_context", "knowledge", "advisory"]


def ask(missing: str, question: str, question_type: str = "decision"):
    return calls(("ask_farmer", {"question_type": question_type, "missing": missing, "question": question}))


# Functions, not constants: a message object used twice in one conversation would keep its first id and
# replace the earlier message instead of adding a new one.
def ask_field():
    return ask("field", "Which field is this about?")


def ask_problem():
    return ask("problem", "What problem are you seeing: a pest or a disease?")


def last_tool_reply(models) -> str:
    """What the orchestrator's model read as the result of its last tool call."""
    return models["orchestrator"].received[-1][-1].text


def test_each_question_type_has_a_definition_of_what_it_needs():
    assert NEEDS == {"decision": ("field", "problem"), "field_state": ("field",), "knowledge": ()}


def test_a_new_farmer_is_asked_for_the_field_before_any_specialist_runs(client, vector_store):
    _, models = use_orchestrator(vector_store, orchestrator=[ask_field()])

    body = chat(client, "Should I spray?")

    assert body["status"] == "needs_clarification"
    assert body["answer"] == "Which field is this about?"
    assert body["thread_id"]
    assert body["tools_called"] == ["ask_farmer"]
    assert body["findings"] == {}
    assert all(models[name].calls == 0 for name in SPECIALISTS)


def test_replies_on_the_thread_continue_to_a_normal_answer(client, vector_store):
    use_orchestrator(
        vector_store,
        orchestrator=[
            ask_field(),
            ask_problem(),
            calls(("save_requirements", {**REQUIREMENTS, "problem": "leaf blast", "timeframe": "this week"})),
            calls(("ask_advisory_agent", {"decision": "Should the farmer spray for leaf blast this week?"})),
        ],
        advisory=[AIMessage(content="Wait until the rain passes, then spray.")],
    )

    first = chat(client, "Should I spray?")
    second = chat(client, "Minneriya", thread_id=first["thread_id"])
    third = chat(client, "Leaf blast", thread_id=first["thread_id"])

    assert [first["status"], second["status"], third["status"]] == [
        "needs_clarification", "needs_clarification", "answered"]
    assert second["tools_called"] == ["ask_farmer"]
    assert third["tools_called"] == ["save_requirements", "ask_advisory_agent"]
    assert third["answer"] == "Wait until the rain passes, then spray."


def test_a_field_given_in_a_reply_is_not_asked_for_again(client, vector_store):
    _, models = use_orchestrator(
        vector_store,
        orchestrator=[
            ask_field(),
            calls(("save_requirements", {**REQUIREMENTS, "problem": "spraying", "timeframe": "now"})),
            ask_field(),
            ask_problem(),
        ],
    )

    first = chat(client, "Should I spray?")
    second = chat(client, "Minneriya", thread_id=first["thread_id"])

    assert f"the farmer's field is known: {MINNERIYA}" in last_tool_reply(models)
    assert second["guardrails"] == ["clarification_skipped"]
    assert second["answer"] == "What problem are you seeing: a pest or a disease?"


def test_a_question_the_farmer_did_not_answer_can_be_asked_again(client, vector_store):
    # Found by the eval: asked for the problem, the farmer named the field. The problem is still unknown.
    use_orchestrator(vector_store, orchestrator=[ask_problem(), ask_problem()])

    first = chat(client, "Should I spray?")
    second = chat(client, "Minneriya", thread_id=first["thread_id"])

    assert second["status"] == "needs_clarification"
    assert second["guardrails"] == []


def test_never_more_than_two_questions_in_a_row(client, vector_store):
    _, models = use_orchestrator(
        vector_store,
        orchestrator=[ask_field(), ask_problem(), ask_problem(),
                      AIMessage(content="I need the field to advise you. Tell me when you know it.")],
    )

    first = chat(client, "Should I spray?")
    chat(client, "not sure", thread_id=first["thread_id"])
    third = chat(client, "I don't know", thread_id=first["thread_id"])

    assert third["status"] == "answered"
    assert "two questions in a row" in last_tool_reply(models)


def test_a_known_field_is_never_asked_for(client, vector_store):
    replies = dict(FIELD_STATE)
    replies["orchestrator"] = FIELD_STATE["orchestrator"] + [ask_field(), ask_problem()]
    _, models = use_orchestrator(vector_store, **replies)

    chat(client, "Is my Minneriya field stressed?")  # saves the farmer's field
    body = chat(client, "Should I spray?")  # a new conversation, same farmer

    assert f"the farmer's field is known: {MINNERIYA}" in models["orchestrator"].received[-1][-1].text
    # The rejected field question was not sent; the question about the problem was.
    assert body["status"] == "needs_clarification"
    assert body["answer"] == "What problem are you seeing: a pest or a disease?"


def test_another_farmer_with_no_saved_field_is_still_asked(client, vector_store):
    replies = dict(FIELD_STATE)
    replies["orchestrator"] = FIELD_STATE["orchestrator"] + [ask_field()]
    use_orchestrator(vector_store, **replies)

    chat(client, "Is my Minneriya field stressed?", user_id="farmer-101")
    body = chat(client, "Should I spray?", user_id="farmer-102")

    assert body["status"] == "needs_clarification"


def test_a_knowledge_question_is_never_held_up(client, vector_store):
    _, models = use_orchestrator(
        vector_store,
        orchestrator=[ask("field", "Which field?", question_type="knowledge"),
                      AIMessage(content="The guide does not give a rate for that variety.")],
    )

    body = chat(client, "What is the urea rate for Bg 352?")

    assert body["status"] == "answered"
    assert "a knowledge question does not need the field" in last_tool_reply(models)


def test_two_questions_in_one_message_are_not_sent(client, vector_store):
    _, models = use_orchestrator(
        vector_store,
        orchestrator=[ask("field", "Which field is it? And what are you spraying for?"), ask_field()],
    )

    body = chat(client, "Should I spray?")

    assert "ask one short question about the field only" in last_tool_reply(models)
    assert body["answer"] == "Which field is this about?"


def test_asking_together_with_other_tools_runs_none_of_them(client, vector_store):
    _, models = use_orchestrator(
        vector_store,
        orchestrator=[calls(("ask_farmer", {"question_type": "decision", "missing": "field", "question": "Which field?"}),
                            ("ask_weather_agent", {"task": "Rain last week"})),
                      ask_field()],
    )

    body = chat(client, "Should I spray?")

    assert models["weather"].calls == 0
    assert body["status"] == "needs_clarification"
    assert body["tools_called"] == ["ask_farmer", "ask_weather_agent", "ask_farmer"]


def test_a_question_with_everything_it_needs_is_answered_without_asking(client, vector_store):
    use_orchestrator(vector_store, **FIELD_STATE)

    body = chat(client, "Is my Minneriya field stressed?")

    assert body["status"] == "answered"
    assert "ask_farmer" not in body["tools_called"]
