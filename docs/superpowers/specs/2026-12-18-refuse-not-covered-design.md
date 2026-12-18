# 4.4 Refuse "not covered" answers

Task 4.4 in [PROGRESS.md](../../../PROGRESS.md). Fixes a gap in 4.1's grounding
(`grounding/grounded_answer.py`), found by 4.3's e2e refusal test.

The owner skipped the design questions ("follow best practices"), so the design calls below are
the builder's.

## The problem

Asked "Can I bring my dog to the office?", the model sometimes drafts a sentence such as "The
policies do not mention pets", cites an unrelated section and copies a real phrase from it. The
quote match only checks that the quote is in the cited section, so the sentence passes. The person
then gets a cited non-answer. They should get the refusal ("This is not covered in your HR
policies.").

Two e2e tests are `xfail` because of this:
`tests/e2e/test_ask_end_to_end.py::test_uncovered_question_is_refused` and
`tests/e2e/test_sample_policies_end_to_end.py::test_question_no_policy_covers_is_refused`.

## Goal

When the retrieved sections don't answer the question, the person gets the refusal, not a
sentence that says the policies don't cover it. Questions the policies do answer are still
answered.

## Design: the model states coverage first, and code enforces it

This is the common abstention pattern for grounded generation: the model makes an explicit,
structured decision on whether the context answers the question, and code acts on that decision.
Parsing the answer's wording is not used.

### `grounding/answer_schema.py`

`DraftAnswer` gets a new **first** field:

```python
sections_answer_question: bool = Field(
    description="true only if the policy sections state the answer to the question; false if "
    "they do not, including when they only touch the topic or say nothing about it."
)
```

- It comes before `sentences`. With constrained decoding, Ollama generates fields in schema order,
  so the model decides on coverage before it writes any sentence. Pydantic keeps declaration order
  in the JSON schema. A unit test pins that order in the request body.
- The `sentences` description and the class docstring change to: empty when
  `sections_answer_question` is false.
- Required, no default: a reply without the field doesn't match the schema and raises
  `AnswerGenerationError`, as every other malformed reply does now.

### `grounding/grounded_answer.py`

- **Prompt rules** (`ANSWER_SYSTEM_RULES`): replace "If the sections do not answer the question,
  return no sentences." with two rules:
  - "First decide whether the sections answer the question. If they do not, set
    sections_answer_question to false and return no sentences."
  - "Never write a sentence saying the policies do not cover, mention or address something."
- **`answer()`**: if `draft.sections_answer_question` is false, refuse, whatever sentences came
  back, and skip the quote match for them. If it is true, nothing changes: quote match, and
  refuse when nothing survives.
- **Log**: the `answer grounded` line gains `sections_answer_question` (a bool, no text). It tells
  "the model said not covered" apart from "every quote failed". `drafted_count` still counts the
  sentences the model returned, so a model that says false but still writes sentences shows up in
  the logs. For the no-sections path, no model call is made, so the field is logged as `None`.

`GroundedAnswer`, `CitedSentence`, the API response and the messages don't change.

### Tests

Unit (`tests/grounding/`, fake Ollama transport, as today):

- false with no sentences → refusal.
- false with a sentence whose quote matches → refusal. This is the bug, pinned without the model.
- true with matching quotes → answered (the existing tests' replies gain the field).
- true with no matching quote → refusal (existing, reply gains the field).
- a reply missing the field → `AnswerGenerationError`.
- the request's `format` schema lists `sections_answer_question` before `sentences`, and both are
  required.
- the log line carries `sections_answer_question` and still no question, section or sentence text.

E2E (live stack, real `qwen3.5:9b`):

- Remove the two `xfail` marks.
- The samples' refusal test asks three uncovered questions instead of one: the dog question and
  two more the builder confirms appear in none of the five sample PDFs nor the fixture handbook
  (for example a gym membership, a company car for personal use). One uncovered question is too
  thin a check for a prompt change.
- Every existing answered e2e test must still pass: the five sample questions and the handbook
  question. A new false refusal is a regression, not an acceptable trade.

## Non-goals

- No text heuristics (searching sentences for "not covered", "does not mention" and so on). That
  breaks on paraphrase and may drop a real answer such as "Pets are not allowed".
- No second model call or NLI check of whether a quote supports its sentence (HHEM was dropped in
  2.9; 6.1 owns the LLM call budget).
- No retrieval score threshold. Reranker scores aren't calibrated across questions, and 5.1's evals
  are where a threshold would be tuned.
- No change to the API, the messages, or the retriever.

## Anti-goals

- Answered questions starting to refuse. The coverage decision must not make the model timid.
- A refusal that still shows sentences or citations.

## If the real model still fails

If an uncovered e2e question still gets an answer after this change, try one prompt adjustment
(for example, an example of a topic-adjacent section that does not answer the question). If that
doesn't fix it, stop and report the failing question and the logged
`sections_answer_question` / `drafted_count` / `kept_count`. Don't stack heuristics on top.

## Done when

- `make lint` passes, and `make image` builds.
- `make up` and `make test-e2e` pass with no `xfail` left for 4.4, run at least twice (temperature
  0, but GPU decoding isn't guaranteed bit-identical).
- PROGRESS.md: 4.4 ticked, with a log line that records the e2e result.
- The branch changes `src/`, so the owner runs the clean-code review before merge (CLAUDE.md).
