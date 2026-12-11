# Extension design note

Two extension cases from the specification: **Case 5, Ask First** and **Case 3, Safety Net**.

## Case 5: Ask First

### Problem

A new farmer asks "Should I spray?". The baseline either guesses (a field, a problem) or runs every
specialist on almost nothing, which costs time and tokens and produces advice nobody asked for.

### Design

The orchestrator gets one new tool, `ask_farmer(question_type, missing, question)`. It still decides
*when* to ask, because it already understands the question. Code decides whether it *may* ask:

| Rule | Where | Why code, not prompt |
|---|---|---|
| What each question type needs: decision → field and problem; field state → field; knowledge → nothing | `NEEDS` in `clarify.py` | It is the definition the case asks for, and a knowledge question must never be held up |
| Never ask for the field when one is known (this thread's requirements, or the farmer's saved field) | `known_field` | Must-have 4; the field is in state and in the store, so it can be checked exactly |
| Never more than two questions in a row | `questions_in_a_row` | Must-have 3; counted from the thread's messages, so no extra state |
| One question per message | question-mark count | The case says "one short question" |
| `ask_farmer` must be the only tool call | `AskFirst.after_model` | "Before any specialist runs" |

A question that passes ends the turn: `ask_farmer` is `return_direct`, so the question is the reply.
`ChatService` sees that the turn ended with `ask_farmer`'s message and returns
`status: "needs_clarification"`; every other turn is `"answered"`. The farmer's reply goes on the same
`thread_id`, and the checkpointer already holds the conversation, so known details are not lost.

A question that breaks a rule is never sent. The `after_model` hook replies to the call with the reason
(for example "the farmer's field is known: SL-PADDY-MINNERIYA. Use it.") and sends the model back to
think again. It is recorded as the `clarification_skipped` event, so it appears in `guardrails` and as a
Langfuse score.

### Where it plugs in

```mermaid
flowchart LR
    F([Farmer]) -->|/chat| CS[ChatService]
    CS --> ORC[Orchestrator]
    ORC -->|tool call| AF{AskFirst.after_model<br/>checks the rules}
    AF -->|allowed| Q[ask_farmer<br/>return_direct]
    Q -->|status: needs_clarification| F
    AF -->|refused, with the reason| ORC
    ORC -->|enough detail| SP[save_requirements → specialists → advisory]
    SP -->|status: answered| F
```

| File | Change |
|---|---|
| `backend/src/agrivibe/agents/orchestrator/clarify.py` | New: `ask_farmer`, `NEEDS`, the rules, the `AskFirst` middleware |
| `agents/orchestrator/agent.py` | `AskFirst()` added to the orchestrator's middleware (it registers the tool) |
| `agents/orchestrator/prompts.py` | When to ask, what "problem" means, field first, one detail at a time |
| `agents/orchestrator/memory.py` | `saved_field()` helper, shared by `remember_the_farm` and the field rule |
| `models/chat.py`, `service/chatting.py` | `status` in the `/chat` response |
| `evals/harness.py`, `evals/run_evals.py` | Golden items can carry `history` (earlier messages on the thread) and an expected `status` |

`AskFirst` is a feature, not a guardrail, so `GUARDRAILS=false` keeps it. Routing is unchanged: once the
details are known, the orchestrator routes knowledge, field-state and decision questions as before.

### Alternatives considered

- **A classifier before the orchestrator** (one extra model call that labels the question and extracts
  field and problem). Deterministic routing, but an extra call on every message, and a second place that
  has to understand farmers' questions. Rejected.
- **Prompt only** (the orchestrator asks in plain text). No reliable `status`, and none of the rules can
  be guaranteed. Rejected.
- **Checking the rules inside the tool.** `return_direct` ends the turn whatever the tool returns, so a
  refusal would be sent to the farmer as the answer. That is why the check is an `after_model` hook.
- **LangGraph `interrupt()`.** Built for pausing a run for a human, but resuming needs
  `Command(resume=...)`, a change to the API contract and the frontend. Ending the turn normally keeps
  `/chat` unchanged: the farmer just replies on the same thread.

### Trade-offs

- The model still chooses whether to ask, so it handles phrasings the examples do not list. The cost is
  that a model that never calls `ask_farmer` never asks; the golden items catch that.
- A refused question costs one extra model call. Refusals are rare, and each one is visible as
  `clarification_skipped`.
- The question-mark check is cheap and explainable, but "Which field, and what pest?" has one question
  mark and passes. The eval rubric ("one short question") covers what the check misses.

### Evaluation found two design faults

The first eval runs changed the design (details in `docs/evaluation.md`):

1. A rule "never ask again for the detail just asked" was wrong. Asked for the problem, a farmer answered
   with the field, so the problem was still unknown and the follow-up question was refused. The rule was
   removed. The two-in-a-row limit is what stops a question loop.
2. The model asked "Which fertiliser?" after "Should I fertilise?", and combined two questions in one
   message. The prompt now defines the problem precisely, and the one-question rule became code.

### Known limitation

Only the **field** is checked against memory. The problem lives in the conversation until
`save_requirements` stores it, so "do not ask again for a problem the farmer already gave" is enforced
by the prompt alone. The two-in-a-row limit bounds the damage to one unneeded question.
