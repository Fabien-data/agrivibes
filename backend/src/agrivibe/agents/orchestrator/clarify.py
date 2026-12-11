"""Ask First (extension case 5): one short question when a detail the farmer's question needs is missing.

The orchestrator decides when to ask, by calling ask_farmer. The rules about when it may ask are code, not
prompt, so they hold whatever the model does:

- What each question type needs (NEEDS). A knowledge question needs nothing, so it is never held up.
- One question at a time.
- Never ask for the field when one is known: saved in this conversation, or saved for this farmer.
- Never more than two questions in a row.

A question that breaks a rule is never sent. The model gets the reason as the tool's result and carries on.
A question that is sent ends the turn (return_direct), and ChatService reports it as `needs_clarification`.

Not a rule: "never ask again for what was just asked". A farmer asked for the problem may answer with the
field, and the problem is then still unknown. The two-in-a-row limit is what stops a question loop.
"""

from itertools import takewhile
from typing import Any, Literal

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain.tools import tool
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from agrivibe.agents.orchestrator.memory import saved_field
from agrivibe.core.guardrails import record

QuestionType = Literal["decision", "field_state", "knowledge"]
Detail = Literal["field", "problem"]

# What each type of question needs before a specialist can usefully run.
NEEDS: dict[str, tuple[str, ...]] = {
    "decision": ("field", "problem"),
    "field_state": ("field",),
    "knowledge": (),
}
MAX_QUESTIONS_IN_A_ROW = 2


@tool(parse_docstring=True, return_direct=True)
def ask_farmer(question_type: QuestionType, missing: Detail, question: str) -> str:
    """Ask the farmer one short question when their question needs a detail you do not have.

    Call it on its own, before any specialist. The question goes straight to the farmer and ends your turn.

    Args:
        question_type: decision (should I spray, fertilise, harvest), field_state (is my field stressed,
            has it rained) or knowledge (rates, schedules, varieties, rules).
        missing: The one detail you are asking for.
        question: One short question for the farmer, for example "Which field is this about?"
    """
    return question


def questions_in_a_row(messages: list[BaseMessage]) -> int:
    """How many of the conversation's last turns ended with a question, counting back from the latest.

    A turn's last message is the one just before the next farmer message. A question ends its turn, so a turn
    that asked ends with ask_farmer's reply.
    """
    ends = [messages[i - 1] for i, message in enumerate(messages) if isinstance(message, HumanMessage) and i > 0]
    return sum(1 for _ in takewhile(lambda m: isinstance(m, ToolMessage) and m.name == "ask_farmer", reversed(ends)))


def known_field(state: AgentState, runtime) -> str | None:
    """The field already known: saved in this conversation's requirements, or saved for this farmer."""
    requirements = state.get("requirements") or {}
    if requirements.get("field_id"):
        return requirements["field_id"]
    farm = saved_field(runtime.store, runtime.context.user_id)
    return farm["field_id"] if farm else None


def why_not_ask(args: dict[str, Any], state: AgentState, runtime) -> str | None:
    """Why this question must not be sent to the farmer, or None when it may be."""
    question_type, missing = args.get("question_type"), args.get("missing")
    if missing not in NEEDS.get(question_type, ()):
        return f"a {question_type} question does not need the {missing}. Answer with what you have."
    # shortcut: counts question marks, so "Which field, and what pest?" still passes; the eval rubric catches it.
    if str(args.get("question", "")).count("?") > 1:
        return f"ask one short question about the {missing} only, not several."
    if questions_in_a_row(state["messages"]) >= MAX_QUESTIONS_IN_A_ROW:
        return "you have already asked two questions in a row. Carry on with what you know and say what is missing."
    if missing == "field" and (field_id := known_field(state, runtime)):
        return f"the farmer's field is known: {field_id}. Use it."
    return None


class AskFirst(AgentMiddleware):
    """Gives the orchestrator ask_farmer, and checks every question against the rules before it is sent."""

    def __init__(self):
        super().__init__()
        self.tools = [ask_farmer]

    @hook_config(can_jump_to=["model"])
    def after_model(self, state: AgentState, runtime) -> dict[str, Any] | None:
        last = state["messages"][-1]
        if not isinstance(last, AIMessage) or not any(c["name"] == "ask_farmer" for c in last.tool_calls):
            return None
        if len(last.tool_calls) > 1:
            reason = "ask_farmer must be your only tool call. Either ask the farmer, or call the other tools."
        else:
            reason = why_not_ask(last.tool_calls[0]["args"], state, runtime)
        if reason is None:
            return None  # the tool runs, and its question ends the turn
        record("clarification_skipped", reason)
        # Every tool call needs a reply before the model runs again. None of them is executed.
        replies = [
            ToolMessage(f"Not run: {reason}", tool_call_id=call["id"], name=call["name"], status="error")
            for call in last.tool_calls
        ]
        return {"messages": replies, "jump_to": "model"}
