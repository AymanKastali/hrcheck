# 4.4 Refuse "Not Covered" Answers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When the retrieved sections don't answer the question, `POST /ask` returns the refusal instead of a cited "the policies don't cover this" sentence.

**Architecture:** `DraftAnswer` gets a required first field, `sections_answer_question: bool`, so the model decides on coverage before it writes any sentence. `PolicyAnswerer.answer()` refuses whenever that field is false and ignores the sentences. Quote match stays as it is for answers the model says are covered.

**Tech Stack:** Python 3.14, Pydantic, LangChain `ChatOllama` structured output (`json_schema`), pytest with a fake Ollama transport, live stack for e2e.

**Spec:** `docs/superpowers/specs/2026-12-18-refuse-not-covered-design.md`

## Global Constraints

- Field name exactly `sections_answer_question`, type `bool`, required (no default), declared **before** `sentences`.
- Field description (exact): `"true only if the policy sections state the answer to the question; false if they do not, including when they only touch the topic or say nothing about it."`
- Prompt rules replace `If the sections do not answer the question, return no sentences.` with these two lines (exact):
  - `First decide whether the sections answer the question. If they do not, set sections_answer_question to false and return no sentences.`
  - `Never write a sentence saying the policies do not cover, mention or address something.`
- No text heuristics, no second model call, no score threshold, no change to `GroundedAnswer`, the API or the messages.
- Logs and errors still carry no question, section text or model output. The new log field is a bool (or `None` when no model call was made).
- Ruff all rules and ty with warnings as errors. Fix the code and add no ignores.
- **Commits (CLAUDE.md overrides the skill):** no commit per task. Commit and push once, on branch `4.4-refuse-not-covered` (already created), after the whole feature works, `make lint` passes and `make image` builds. Spec, plan and PROGRESS.md go in that same push.
- The branch changes `src/`, so after `make lint` passes, ask the owner to run `/clean-code:review <files from git diff --name-only main...HEAD -- src/> --fix`.

## Review Focus

- **Model says "not covered" but still writes a sentence with a valid quote** (the bug). Expected: refusal, no sentences. Pinned in Task 1 (`test_not_covered_refuses_even_with_matching_quotes`).
- **Model omits the new field** (an older model, or a schema the runtime doesn't enforce). Expected: `AnswerGenerationError`, the same 503 path as any malformed reply. Pinned in Task 1 (`not_a_draft`-style case `missing_coverage_decision`).
- **The schema puts `sentences` before the decision.** Pydantic or LangChain could reorder fields, and the model would write sentences first. Expected: the request's `format` lists `sections_answer_question` first. Pinned in Task 1 (`test_schema_asks_for_coverage_before_sentences`).
- **A covered question starts to refuse** because the model became timid. Expected: every existing answered e2e test still passes. Checked in Task 2, step 4.
- **A different uncovered question gets through.** Expected: refusal for each of three uncovered questions. Pinned in Task 2 (parametrized refusal test).

---

### Task 1: Coverage decision in the schema and the answerer

**Files:**
- Modify: `src/hrcheck/grounding/answer_schema.py` (`DraftAnswer`)
- Modify: `src/hrcheck/grounding/grounded_answer.py` (`ANSWER_SYSTEM_RULES`, `answer()`, `_log_answer`)
- Test: `tests/grounding/test_grounded_answer.py`
- Test: `tests/grounding/test_quote_match.py` (the `draft()` helper only)

**Interfaces:**
- Produces: `DraftAnswer.sections_answer_question: bool` (first field). `answer()` signature unchanged. The `answer grounded` log line gains `sections_answer_question: bool | None`.

- [ ] **Step 1: Update the existing tests' replies, then write the failing tests**

In `test_quote_match.py`, `draft()` passes `sections_answer_question=True`. In `test_grounded_answer.py`, `MATCHING_REPLY`, the reply in `test_only_matching_sentences_are_kept` and both replies in `test_no_matching_quote_refuses` gain `"sections_answer_question": True`. Add:

```python
NOT_COVERED_REPLY = {
    "sections_answer_question": False,
    "sentences": [
        {"text": "Pets are not mentioned.", "chunk_id": 7, "quote": "25 days of annual leave"}
    ],
}


@pytest.mark.parametrize(
    "reply", [{"sections_answer_question": False, "sentences": []}, NOT_COVERED_REPLY]
)
def test_not_covered_refuses_even_with_matching_quotes(reply: object) -> None:
    answer = answerer_for(ollama_reply(reply)).answer(QUESTION, [section(7)])

    assert answer == REFUSAL


def test_schema_asks_for_coverage_before_sentences() -> None:
    requests: list[httpx.Request] = []

    answerer_for(ollama_reply(MATCHING_REPLY), requests).answer(QUESTION, [section(7)])

    schema = json.loads(requests[0].content)["format"]
    assert list(schema["properties"]) == ["sections_answer_question", "sentences"]
    assert set(schema["required"]) == {"sections_answer_question", "sentences"}


def test_not_covered_answer_logs_the_decision() -> None:
    with capture_logs() as logs:
        answerer_for(ollama_reply(NOT_COVERED_REPLY)).answer(QUESTION, [section(7)])

    (event,) = [log for log in logs if log["event"] == "answer grounded"]
    assert event["sections_answer_question"] is False
    assert event["drafted_count"] == 1
    assert event["refused"] is True
    assert "Pets are not mentioned." not in repr(logs)
```

Add a `missing_coverage_decision` handler (replies `{"sentences": []}`, no field) to the `test_model_failures_raise_answer_generation_error` parametrize list. In `test_successful_answer_logs_counts_only` assert `event["sections_answer_question"] is True`. In `test_no_sections_refuses_without_calling_the_model` capture logs and assert the event's `sections_answer_question is None`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/grounding -v`
Expected: the new tests FAIL (`sections_answer_question` missing from the schema and the log, the not-covered reply answered). `test_quote_match.py` fails on the unknown keyword. Everything else passes.

- [ ] **Step 3: Add the field and enforce it**

- `answer_schema.py`: add the field from Global Constraints before `sentences`. Change the `sentences` description to `"The sentences of the answer; empty when sections_answer_question is false."` and update the class and module docstrings to match.
- `grounded_answer.py`: apply the two prompt rules from Global Constraints. In `answer()`, right after `_draft`, refuse when `not draft.sections_answer_question`, with no quote match, logging `kept_count=0`. `_log_answer` takes a keyword `sections_answer_question: bool | None` and logs it. The no-sections path passes `None`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/grounding tests/api -v`
Expected: all PASS.

- [ ] **Step 5: Gate**

Run: `make lint`
Expected: every hook passes.

---

### Task 2: Live refusal on the real model

**Files:**
- Modify: `tests/e2e/test_ask_end_to_end.py` (remove the `xfail` on `test_uncovered_question_is_refused`)
- Modify: `tests/e2e/test_sample_policies_end_to_end.py` (remove the `xfail`, parametrize the refusal test)
- Modify: `PROGRESS.md`

**Interfaces:**
- Consumes: Task 1's behaviour through `POST /ask`. No new code interfaces.

- [ ] **Step 1: Pick two more uncovered questions**

Confirm that neither topic appears in any of the five `policies/*.pdf` nor the fixture handbook. Extract the text with Docling via `hrcheck.ingestion.parse_document`, or with `pdftotext`, then grep. Start from "Does the company pay for a gym membership?" and "Can I use a company car for personal trips?". Replace any question whose topic does appear.

- [ ] **Step 2: Parametrize the refusal test**

```python
UNCOVERED_QUESTIONS = [
    "Can I bring my dog to the office?",
    # the two confirmed in step 1
]


@pytest.mark.usefixtures("ingested_samples")
@pytest.mark.parametrize("question", UNCOVERED_QUESTIONS)
def test_question_no_policy_covers_is_refused(question: str) -> None:
    response = ask(question)

    assert response.status_code == HTTPStatus.OK, response.text
    answer = response.json()
    assert answer["sentences"] == [], answer
    assert answer["refusal_message"] == NOT_COVERED_MESSAGE
```

Remove both 4.4 `xfail` marks. `grep -rn "4.4" tests/` must then find nothing.

- [ ] **Step 3: Build and start the stack**

Run: `make image && make up`
Expected: image builds, and every service reports healthy.

- [ ] **Step 4: Run e2e twice**

Run: `make test-e2e`, then again.
Expected: both runs fully pass. That covers the three refusals, the five sample answers, the handbook answer and ingestion. If an uncovered question is still answered, follow the spec's "If the real model still fails": make one prompt adjustment, then stop and report the question and its `docker compose logs api` line (`sections_answer_question`, `drafted_count`, `kept_count`). If a covered question now refuses, stop and report it too. Don't loosen any assertion.

- [ ] **Step 5: PROGRESS.md**

Tick 4.4 and add a log line at the top of the Log: `- 2026-12-18: 4.4 ...`. It says what landed (the field, prompt rules, enforcement, log field), the e2e result (both runs, the three uncovered questions, refusal and answer timings) and any prompt adjustment made.

- [ ] **Step 6: Final gate, commit, push, PR**

Run `make lint`. Then make one commit with spec, plan, `src/`, tests and PROGRESS.md, push, and open a PR titled `4.4 Refuse "not covered" answers`. Ask the owner for the clean-code review (Global Constraints). Wait for CI, then report the PR link and status. Do not merge.
