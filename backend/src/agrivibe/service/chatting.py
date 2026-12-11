import logging
from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from agrivibe.agents.orchestrator.memory import FarmerContext
from agrivibe.core.guardrails import record, redact_pii, start_recording
from agrivibe.core.tracing import Observability, run_config
from agrivibe.models.chat import ChatResponse
from agrivibe.service.answering import current_turn
from agrivibe.service.language import (
    UNTRANSLATED_REPLY,
    UNVERIFIED_NOTE,
    Language,
    Translator,
    added_in_translation,
    detect_language,
    has_sinhala,
    missing_in_translation,
)

logger = logging.getLogger(__name__)


def tools_called(messages: list[BaseMessage]) -> list[str]:
    """Lists the tools the orchestrator called, in order.

    Args:
        messages: The orchestrator's messages for one turn.

    Returns:
        The tool names. A specialist's own tool calls are not here: they stay inside
        the specialist's run.
    """
    return [call["name"] for message in messages if isinstance(message, AIMessage) for call in message.tool_calls]


class ChatService:
    """Runs the farmer's messages through the orchestrator."""

    def __init__(
        self,
        orchestrator,
        tracer: BaseCallbackHandler | None = None,
        observability: Observability | None = None,
        tags: list[str] | None = None,
        translator: Translator | None = None,
    ):
        """Initializes the service.

        Args:
            orchestrator: The agent built by `build_orchestrator`.
            tracer: A callback handler to trace with, or None. Tests pass a recording one.
            observability: Langfuse, one trace per turn with a known id (Lesson 3). Takes precedence over `tracer`.
            tags: Tags for every trace, for example ["guardrails:on"].
            translator: The language layer (Case 7). Without it every message is treated as English.
        """
        self.orchestrator = orchestrator
        self.tracer = tracer
        self.observability = observability
        self.tags = tags or []
        self.translator = translator
        # Each conversation's language, so a short reply ("Minneriya") keeps it. In process memory, like the
        # conversations themselves, so both reset when the app restarts.
        self.languages: dict[str, Language] = {}

    async def chat(self, message: str, user_id: str, thread_id: str | None = None) -> ChatResponse:
        """Sends one message to the orchestrator and returns its reply, in Sinhala for a Sinhala conversation.

        Args:
            message: What the farmer wrote.
            user_id: Who wrote it. Keys the farmer's long-term memory.
            thread_id: The conversation to continue. A new one is started when empty.

        Returns:
            The reply, the tools the orchestrator called for it, and the saved requirements
            and findings.
        """
        thread_id = thread_id or str(uuid4())
        trace_id, tracer = None, self.tracer
        if self.observability is not None:
            trace_id, tracer = self.observability.new_trace()
        config = run_config("chat", thread_id, tracer, user_id, self.tags)
        events = start_recording()  # guardrails, tool errors and translation failures append here during the turn
        language = self.language(message, thread_id)
        reply = await self.reply(message, language, user_id, config)
        if self.observability is not None and trace_id is not None:
            self.observability.record_events(trace_id, events)
        return ChatResponse(
            message=redact_pii(message),
            user_id=user_id,
            thread_id=thread_id,
            trace_id=trace_id,
            guardrails=sorted({name for name, _ in events}),
            language=language,
            **reply,
        )

    def language(self, message: str, thread_id: str) -> Language:
        """Detects the message's language and keeps it as the conversation's language."""
        if self.translator is None:
            return "en"
        self.languages[thread_id] = detect_language(message, self.languages.get(thread_id))
        return self.languages[thread_id]

    async def reply(self, message: str, language: Language, user_id: str, config) -> dict:
        """Runs the orchestrator on the message, in English, and returns the reply's fields of ChatResponse."""
        question = message
        # Any Sinhala letter is translated, even in an English message: the agents only ever see English, or the
        # model mirrors the Sinhala. A Latin-letter reply ("Minneriya") needs no translation.
        if self.translator is not None and has_sinhala(message):
            # Safety Net: the translator is a model too, so it never sees the farmer's NIC or phone number.
            question = await self.in_english(redact_pii(message), config)
            if question is None:  # no agent runs on a question we can't trust
                return {"answer": UNTRANSLATED_REPLY, "status": "answered", "tools_called": [], "requirements": None,
                        "findings": {}}
        result = await self.orchestrator.ainvoke(
            # The empty findings clear the last question's evidence (see merge_findings).
            {"messages": [{"role": "user", "content": question}], "findings": {}},
            config,
            context=FarmerContext(user_id=user_id),
        )
        last = result["messages"][-1]
        # ask_farmer ends the turn with its question (return_direct), so a turn that asked ends with its reply.
        asked = isinstance(last, ToolMessage) and last.name == "ask_farmer"
        # Safety Net: the model never sees the farmer's NIC or phone number (PIIMiddleware), but documents and tool
        # output can carry them too. This is the one place every reply leaves the backend, so hide them here.
        answer = redact_pii(last.text)
        if language == "si":
            answer = await self.in_sinhala(answer, config)
        return {
            "answer": answer,
            "status": "needs_clarification" if asked else "answered",
            "tools_called": tools_called(current_turn(result["messages"])),
            "requirements": result.get("requirements"),
            "findings": redact_pii(result.get("findings") or {}),
        }

    async def in_english(self, message: str, config) -> str | None:
        """Translates the farmer's message, or returns None when it can't be translated or trusted.

        Added numbers are allowed on the way in: a number the farmer wrote as a word can come back in digits.
        """
        try:
            english = await self.translator.to_english(message, config)
        except Exception as error:
            logger.exception("translating the message to English failed")
            record("translation_failed", f"to English: {type(error).__name__}")
            return None
        if missing := missing_in_translation(message, english):
            record("translation_check_failed", f"to English lost or changed: {', '.join(missing)}")
            return None
        return english

    async def in_sinhala(self, english: str, config) -> str:
        """Translates the answer, or keeps it in English with a Sinhala note when the translation can't be trusted.

        A wrong number, date or field ID in advice is worse than an answer in English, so the translation must
        keep every one of them and add none (an invented dose never passed the dose check).
        """
        try:
            sinhala = await self.translator.to_sinhala(english, config)
        except Exception as error:
            logger.exception("translating the answer to Sinhala failed")
            record("translation_failed", f"to Sinhala: {type(error).__name__}")
            return f"{english}\n\n{UNVERIFIED_NOTE}"
        problems = missing_in_translation(english, sinhala) + [f"added {n}" for n in added_in_translation(english, sinhala)]
        if problems:
            record("translation_check_failed", f"to Sinhala lost, changed or added: {', '.join(problems)}")
            return f"{english}\n\n{UNVERIFIED_NOTE}"
        return redact_pii(sinhala)
