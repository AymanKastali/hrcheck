# 2.1 Document metadata model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `DocumentMetadata(...)` accepts well-formed upload metadata and rejects anything else with a `ValidationError` naming the field.

**Architecture:** One module, `src/hrcheck/document_metadata.py`, outside the import-linter layers: an `EmployeeGroup` `StrEnum` and a frozen pydantic `DocumentMetadata` model. Country uses `pydantic_extra_types.country.CountryAlpha2`.

**Tech Stack:** Python 3.14, pydantic v2, pydantic-extra-types[pycountry], pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-document-metadata-design.md`

## Global Constraints

- `EmployeeGroup` values exactly: `everyone`, `full_time`, `part_time`, `contractor`, `manager`.
- `policy_name`: trimmed, 1–200 chars. `version`: trimmed, 1–50 chars. Other fields are not trimmed.
- `employee_groups: frozenset[EmployeeGroup]`, non-empty, `everyone` alone or not at all.
- Model `frozen=True`, `extra="forbid"`. Future `effective_date` allowed.
- Context7 before using any library API not already in this plan.
- Review before commit: run the `clean-code-reviewer` agent on the uncommitted change, fix what it finds, then commit.
- No `PROGRESS.md` edit. Never merge the PR (CLAUDE.local.md). Stop once CI passes and report.

## Review Focus

1. Duplicate groups in the input (`["manager", "manager"]`): accepted as one group → `test_duplicate_groups_collapse`.
2. An impossible date (`"2026-02-30"`): rejected → in `test_invalid_metadata_is_rejected`.
3. Whitespace-only name (`"   "`): rejected after trimming → in `test_invalid_metadata_is_rejected`.
4. Lowercase country (`"ae"`): behaviour pinned either way → `test_lowercase_country`.
5. JSON round trip turning the frozenset into a list and back → `test_json_round_trip`.

---

### Task 1: `EmployeeGroup` and `DocumentMetadata`

**Files:**
- Modify: `pyproject.toml`, `uv.lock`
- Create: `src/hrcheck/document_metadata.py`
- Test: `tests/test_document_metadata.py`

**Interfaces:**
- Produces: `hrcheck.document_metadata.EmployeeGroup(StrEnum)`; `hrcheck.document_metadata.DocumentMetadata` with `policy_name: str`, `version: str`, `effective_date: date`, `country: CountryAlpha2`, `employee_groups: frozenset[EmployeeGroup]`. Used later by 2.6 (storage mapping), 2.8 (upload) and 3.1/3.2 (filters).

- [ ] **Step 1:** `uv add "pydantic-extra-types[pycountry]"`; confirm `from pydantic_extra_types.country import CountryAlpha2` imports on 3.14.
- [ ] **Step 2: Write the failing tests.** A `valid_input()` helper returns `{"policy_name": "Leave policy", "version": "v3", "effective_date": "2026-01-01", "country": "AE", "employee_groups": ["full_time", "part_time"]}`.
  - `test_valid_metadata_is_parsed`: `model_validate(valid_input())` gives `effective_date == date(2026, 1, 1)`, `country == "AE"`, `employee_groups == frozenset({EmployeeGroup.FULL_TIME, EmployeeGroup.PART_TIME})`.
  - `test_names_are_trimmed`: `policy_name="  Leave policy  "`, `version=" v3 "` → `"Leave policy"`, `"v3"`.
  - `test_json_round_trip`: `model_validate_json(m.model_dump_json()) == m`; also `model_validate(m.model_dump()) == m`.
  - `test_duplicate_groups_collapse`: `["manager", "manager"]` → `frozenset({EmployeeGroup.MANAGER})`.
  - `test_everyone_alone_is_accepted`: `["everyone"]` passes.
  - `test_future_effective_date_is_accepted`: `"2030-01-01"` passes.
  - `test_invalid_metadata_is_rejected`, parametrized `(field, value)`, each asserting `ValidationError` whose `errors()[0]["loc"][0] == field`: `("policy_name", "   ")`, `("policy_name", "x" * 201)`, `("version", "")`, `("version", "x" * 51)`, `("effective_date", "2026-02-30")`, `("effective_date", "next week")`, `("country", "XX")`, `("employee_groups", [])`, `("employee_groups", ["intern"])`, `("employee_groups", [" manager"])`, `("employee_groups", ["Manager"])`, `("employee_groups", ["everyone", "manager"])`.
  - `test_extra_field_is_rejected`: `{**valid_input(), "salary_band": "B"}` → `ValidationError`.
  - `test_lowercase_country`: whatever `CountryAlpha2` does with `"ae"` (check first), pin it: either rejected, or normalized to `"AE"`.
  - `test_metadata_is_read_only`: assigning `version` raises `ValidationError`.
- [ ] **Step 3:** `uv run pytest tests/test_document_metadata.py -v` → fails (`ModuleNotFoundError`).
- [ ] **Step 4:** Implement. Trimmed strings via `Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=N)]`. Groups via `Field(min_length=1)` plus one `field_validator("employee_groups")` that rejects `everyone` combined with others. Enum members `EVERYONE = "everyone"` etc. Module docstring: why this is the one validation point (a wrong tag hides a document).
- [ ] **Step 5:** Tests pass; `make lint` passes (import-linter: module sits outside the layers, like `settings.py`).
- [ ] **Step 6:** Review (`clean-code-reviewer`), fix, commit `2.1: add document metadata model`.

### Task 2: PR

- [ ] **Step 1:** Commit spec and plan if not already (`Add spec and plan for task 2.1`).
- [ ] **Step 2:** `git push -u origin 2.1-document-metadata`; open PR titled `2.1 Document metadata model` (no `PROGRESS.md` edit).
- [ ] **Step 3:** Wait for CI; report the link and status. Do not merge.
