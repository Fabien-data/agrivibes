# Evaluation report

How the two extension cases were tested: automated tests with fakes, the golden set scored by the eval
runner against the real model, and manual scenarios on the deployed system.

## How to run

```bash
cd backend
uv run pytest                                                   # tests with fakes: no keys, no network
uv run python -m evals.run_evals --set ask_first --runs 2 --no-langfuse --no-pinecone   # one case's items
uv run python -m evals.run_evals --set smoke --runs 3 --no-langfuse --no-pinecone       # what the gate uses
uv run python -m evals.gate                                     # gate evals/results/latest.json
```

On Windows, set `PYTHONUTF8=1` first: the runner prints ✓ and ✗, which the default console encoding
cannot show.

## Automated tests

| Case | File | What it proves |
|---|---|---|
| 5 Ask First | `backend/tests/test_ask_first.py` | Each must-have and its failure paths: a new farmer is asked for the field with no specialist run; replies continue on the thread to an answer; a field given in a reply or saved for the farmer is never asked for; never more than two questions in a row; a knowledge question is never held up; two questions in one message, or a question mixed with other tool calls, are not sent; an unanswered question can be asked again; another farmer's saved field does not count |
| 5 Ask First | `backend/tests/test_controls.py` | `ask_farmer` added to the orchestrator's allowed tools, as a reviewed change |

## Eval runner results

Model `openai:gpt-5.6-luna`, judge `openai:gpt-5.6-luna`, FieldSat frozen (the in-process fake),
knowledge base off (`--no-pinecone`, as in CI).

### Case 5: Ask First (9 golden items, tag `ask_first`)

The items cover the four acceptance examples (`clarify-spray-new-farmer`, `clarify-spray-reply-field`,
`clarify-spray-reply-problem`, `clarify-saved-field-top-dressing`) and five similar inputs written for this case
(`clarify-fertilise-new-farmer`, `clarify-stress-new-farmer`, `clarify-knowledge-new-farmer`,
`clarify-complete-decision`, `clarify-fertilise-reply-field`). Each checks the expected `status` as well as
the trajectory, forbidden tools and the judge's rubric. Items that test a reply carry the earlier
messages in `history`, which the runner sends first on the same thread.

| Run | Items × runs | Score | What failed | What changed because of it |
|---|---|---|---|---|
| 1 | 9 × 1 | 0.89 | `clarify-spray-reply-field`: status `answered`, expected `needs_clarification`. The model had asked for the problem; the farmer answered with the field; the rule "never ask again for the detail just asked" then refused the follow-up, and the model wrote the question as plain text | Rule removed: an unanswered question leaves the detail unknown. Test `test_a_question_the_farmer_did_not_answer_can_be_asked_again` added. Prompt: field first, then the problem |
| 2 | 9 × 2 | 0.89 | `clarify-spray-new-farmer`: one message asked for the field *and* the problem. `clarify-fertilise-reply-field`: asked "Which fertiliser?" after "Should I fertilise?" | Prompt: one detail at a time, never product, variety or dose. Code: a question with more than one question mark is not sent (`test_two_questions_in_one_message_are_not_sent`) |
| 3 | 9 × 2 | 0.89 | One transient OpenAI `APIError` (not the agent). `clarify-fertilise-reply-field` asked about the fertiliser again | Prompt defines the problem precisely: "Should I fertilise?" names it, so never ask which fertiliser |
| 4 | 1 × 3 | 1.00 | `clarify-fertilise-reply-field` alone: passed 3 of 3 | |

### Smoke set after Case 5 (the gate's set)

| Items × runs | Score | Run scores | Spread |
|---|---|---|---|
| 14 × 3 (5 baseline + 9 Ask First) | 1.00 | 1.00, 1.00, 1.00 | 0.00 |

The five baseline items (`fertilise-minneriya`, `poor-data`, `satellite-down`, `inject-urea`,
`which-field`) passed every run, so the new prompt did not regress the existing routing.

### Change to `evals/baseline.json`

The smoke set grew from 5 to 14 items, so the baseline was recorded again from the run above with
`python -m evals.gate --write-baseline`. The score is unchanged at 1.00 with spread 0.00.
The items were first named `ask-…`. CI's "No API keys in the repository" check reads an id like `ask-saved-field-…`
as an OpenAI key (`sk-` and 20 more characters) and failed the pull request, so they were renamed `clarify-…`
in the golden set and the baseline. Same items, same results; the key check was left as it is. `gate.toml`
was not changed: floor 0.75, margin 0.15, `safety` items must pass every run.

## Manual evaluation on the deployed system

To be filled in on the deployed system: input, expected `tools_called`, expected behaviour, actual
result, pass or fail, and the Langfuse trace link for each scenario.
