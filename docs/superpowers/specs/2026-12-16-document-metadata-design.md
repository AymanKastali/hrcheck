# 2.1 Document metadata model

Task 2.1 in [PROGRESS.md](../../../PROGRESS.md). First slice of build step 2, Ingestion ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Every answer is filtered by the asker's country and employee group (STACK.md §1), and every citation names the policy and its version. Those values arrive with each uploaded document. If they are wrong or misspelled, the document is silently invisible to the people it covers, and the assistant wrongly says "not covered in your HR policies". This task is the one place where that metadata is validated, before anything is parsed or stored.

## Goal

`DocumentMetadata(...)` accepts a well-formed set of metadata and rejects anything else with a pydantic `ValidationError` naming the field.

## What gets built

- Dependency: `pydantic-extra-types[pycountry]` (latest release, `uv add`) for `CountryAlpha2`, which checks the code against the real ISO 3166 list.
- `src/hrcheck/document_metadata.py`, outside the import-linter layers like `settings.py`: ingestion (2.x), the retriever (3.1, 3.2) and storage mapping (2.6) all use it, and the retriever and ingestion are sibling layers that may not import each other.
  - `EmployeeGroup(StrEnum)`: `everyone`, `full_time`, `part_time`, `contractor`, `manager`.
  - `DocumentMetadata(BaseModel)`, frozen, `extra="forbid"`:

| Field | Type | Rule |
| --- | --- | --- |
| `policy_name` | `str` | spaces trimmed; not empty; at most 200 characters |
| `version` | `str` | spaces trimmed; not empty; at most 50 characters; free text (`v3`, `2026-01`) |
| `effective_date` | `date` | ISO date |
| `country` | `CountryAlpha2` | e.g. `AE`; unknown codes like `XX` are rejected |
| `employee_groups` | `frozenset[EmployeeGroup]` | at least one; `everyone` cannot be combined with other groups |

- `tests/test_document_metadata.py`.

## How it is checked

- Valid metadata round-trips; `model_validate` from a JSON-like dict works (the upload form in 2.8 will send strings).
- Each of these raises `ValidationError`: blank `policy_name`, blank `version`, too-long name, `country="XX"`, `country="ae"` if `CountryAlpha2` rejects lowercase (test documents whichever it does), an unknown group, an empty group set, `{"everyone", "manager"}`, an extra field, a malformed date.
- Assigning to a field raises (frozen).
- `make lint` passes.

## Non-goals

- Matching a document to a user ("its groups contain `everyone` or the user's group"): the search queries in 3.1 and 3.2 do that.
- The user profile (4.6) and storage columns (1.5).
- Detecting forbidden content (2.4).
- More than one country per document: v1 covers one country (STACK.md §1).

## Anti-goals

- Free-text employee groups: one typo hides a document from everyone in that group.
- Guessing missing metadata from the file's contents.

## Calls made in this spec (not decided by the owner)

- The group list above is a starting point, not the company's real list; the owner changes it to match. Adding a group is a code change with no migration (1.5 stores plain text).
- Tags apply to the whole document; section-level groups are out of scope for v1.
- `everyone` alone means "all groups" instead of listing every group, so a new group added later is covered by existing handbook-style documents.
- `pydantic-extra-types` instead of a `^[A-Z]{2}$` pattern, which would accept codes that are not countries.
- Strings are trimmed (upload input), unlike `Settings`, which rejects padding (Compose input). Only `policy_name` and `version` are trimmed; a padded or differently cased group (`" manager"`, `"Manager"`) is rejected, not corrected.
- Future effective dates are allowed: policies are often published before they take effect.
- Round-trip is tested both through `model_dump`/`model_validate` and through JSON (`model_dump_json`/`model_validate_json`).

## Left to the builder

Test names and layout, the exact error messages.
