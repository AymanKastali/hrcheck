# 4.3 Sample policy set

A new task, not in the original build order. Added to [PROGRESS.md](../../../PROGRESS.md) as 4.3 on its own branch.

## Why

The pipeline works end to end (`make ingest` → Docling → sections → bge-m3 → Postgres, and `POST /ask` answers from it), but the only document it has ever seen is the 4-page test fixture, `tests/fixtures/handbook.pdf`. To use and judge the assistant we need a realistic document set: several policies, several pages each, with tables, overlapping topics and the detail real HR questions ask about. This task writes that set as PDFs and loads it into the running stack.

## Goals

- Five policy PDFs from one made-up UAE employer, committed to the repo, that read like a real company's HR policies.
- One command, `make ingest-samples`, that loads all five into a running stack. Running it again replaces them.
- Proof that they work: every PDF parses into the expected sections in CI, and on the live stack each policy answers a question from its own content while an out-of-scope question is refused.

## Non-goals

- No pipeline changes (`src/` stays as it is). If a PDF does not parse well, the fix is in the PDF, not the parser.
- The test fixture stays unchanged. Its 4.2 e2e test changes only as "Sharing one database" below says.
- 5.1's evals are not moved onto this set here. That is a separate decision.
- No DOCX versions: only PDFs were asked for.

## Anti-goals (a failure even if it works)

- Any personnel data: no salaries or salary bands, no named or numbered employees, no filled-in forms or records (CLAUDE.md rule). Rules that mention pay in general ("gratuity is 21 days of basic salary per year") are policy, not personnel data, and are fine.
- A real company's name, logo or branding.
- Content that a reader could mistake for legal advice from a real employer. A one-line disclaimer lives in `policies/README.md`, **not** in the PDFs, so it never turns up in answers.

## The company (owner's call: a UAE employer)

- **Larkspur Logistics LLC**, a fictional freight and warehousing company with about 300 staff, its head office in Dubai and a warehouse in Abu Dhabi. It is a mainland company under the UAE Labour Law (Federal Decree-Law No. 33 of 2021 and its executive regulations), not a free zone.
- Amounts in AED. Public holidays are referred to as "as announced by the UAE government each year", not as fixed dates, because Islamic holidays move.
- The figures follow the Labour Law as of 2026 where the law sets them (builder: check each one against the law's text while writing; where the company goes beyond the legal minimum, say so in the policy, as real policies do).

## The five policies

Each policy is a separate PDF of 3 to 6 pages. Headings are numbered (`3.2 Sick leave`) because the splitter takes heading depth from the numbering. Each top-level chapter starts on a new page, so citations have pages to point at. Each starts with the same short front matter: `1 Purpose and scope` (who it covers, effective date 1 January 2026, owner: People team).

| File | Policy name | Must cover (at least) |
|---|---|---|
| `leave-policy.pdf` | Leave Policy | annual leave (2 days a month in the first year after 6 months, 30 calendar days a year after 1 year; carry-over limit; table of entitlements by service); public holidays; sick leave (90 days a year: 15 full pay, 30 half pay, 45 unpaid; certificate rule); maternity (60 days: 45 full, 15 half) and parental leave (5 working days); bereavement; Hajj leave; study leave; unpaid leave; how to request leave |
| `working-hours-and-remote-work-policy.pdf` | Working Hours and Remote Work Policy | standard hours (8 a day, 48 a week maximum; the company's own 40-hour, Monday-to-Friday week); breaks; Ramadan hours (2 hours shorter a day); overtime (approval, 25% premium, 50% between 22:00 and 04:00, rest days); summer midday work ban for outdoor warehouse work (12:30 to 15:00, 15 June to 15 September); remote and hybrid work (eligibility after probation, days a week, equipment, data security at home); flexible hours |
| `travel-and-expenses-policy.pdf` | Travel and Expenses Policy | approval before travel; booking class by flight length (table); per diem rates in AED by destination group (table); hotel limits; mileage for own car in AED per km; what is not reimbursed; claims within 30 days with receipts; corporate card rules |
| `code-of-conduct-and-disciplinary-policy.pdf` | Code of Conduct and Disciplinary Policy | expected behaviour; dress code; gifts and hospitality (value limit in AED, register); conflicts of interest; confidentiality and data protection (UAE PDPL in general terms); social media; anti-harassment and how to report; whistleblowing; the disciplinary steps (verbal warning → written → final → dismissal) and the investigation and appeal process; gross misconduct examples |
| `probation-performance-and-end-of-service-policy.pdf` | Probation, Performance and End of Service Policy | probation (up to 6 months; notice during probation by either side as the law sets it); objectives and the yearly review cycle; rating scale (table, no pay figures); performance improvement plans; resignation and notice periods (30 to 90 days by level, table); end-of-service gratuity (21 days of basic salary per year for the first 5 years, 30 days per year after, capped at 2 years' total pay, per the law); final settlement and clearance; exit interviews |

Deliberate overlaps, so retrieval has to choose: remote work appears in both the working hours policy (rules) and the code of conduct (data security at home); probation appears in the leave policy (leave during probation), the remote work section (eligibility) and its own policy; Ramadan appears in working hours and in the public holidays section.

## How the PDFs are made

- **PDFs only, as in a real deployment (owner's call, changed during the build):** an HR team provides PDFs, not their source text, so `policies/` holds only the PDFs and their metadata. The PDFs were written once with reportlab (already a dependency) in the style of `tests/fixtures/make_handbook.py`: the policy name as the title, numbered headings, body paragraphs, bullet lists, simple tables with a grid, and a page break before each top-level chapter. No generator or Markdown source is kept; a policy changes by replacing its PDF.
- Each PDF has a metadata file beside it: `policies/<file>.json` containing `{"policy_name": "<Policy name>"}`, the format `make ingest` already takes.
- `policies/README.md`: what the set is, the fictional-company disclaimer, how to change a policy, how to ingest.

## How they are loaded

- `make ingest-samples` runs the existing `make ingest FILE=… METADATA=…` once for each `policies/*.pdf` with its `.json`. It needs the stack up (`make up`), like `make ingest`. It stops at the first failure.
- Each run queues the jobs and returns. The jobs finish in the worker (`docker compose logs -f worker`, as for `make ingest`). Re-running replaces each policy, because re-ingesting a policy name already replaces it.
- `README.md` lists the new command.

## How it is checked

- **CI (unit, no stack):** a test parses each committed PDF with the existing `parse_document` and `split_into_sections` and checks it produces sections, that each has pages, and that a known section path per policy is present (for example `3 Annual leave` in the leave policy). This catches a replaced PDF that no longer parses as expected. It also checks every PDF has a matching `.json` that `DocumentMetadata` accepts.
- **e2e (`make test-e2e`, live stack):** run `make ingest-samples` (the samples under their **real** policy names: re-ingesting identical content replaces each policy with itself, so there are never two copies to choose between, and nothing needs cleaning up, because the samples are meant to stay loaded), wait for each job's `ingest finished` line, then ask one question per policy through `POST /ask` that only that policy answers (for example "How many days of sick leave on full pay do I get?"). Expect a non-refused answer whose citations include that policy's name. Then ask one question no policy covers and expect the refusal. The `make ingest` e2e helper in `tests/e2e/stack.py` takes the document path instead of hard-coding the handbook. (My call, from the builder check.)
- **By hand, once:** `make up`, `make ingest-samples`, then the five questions through `curl`; paste the answers (with their citations) into the PR description.
- `make lint` passes.

## Sharing one database with the test handbook (my call, from the builder check)

The samples and the e2e handbook (Example Corp) cover the same topics, and e2e runs against the live database, where the samples now stay loaded. The retriever keeps 6 sections, so Larkspur's leave sections compete with the handbook's.

- The 4.2 e2e test (`tests/e2e/test_ask_end_to_end.py`) currently passes if any citation has the path `3.1 Annual leave`. It is tightened to require that the citation comes from the handbook's run-unique policy name, so a Larkspur section can't make it pass by accident. Its question is one only the handbook answers ("Does Example Corp provide a monitor?"). Changed during the build: naming the company in an annual leave question was not enough, Larkspur's leave policy answered it, and the worker loses some handbook headings (PROGRESS 4.5), so the test checks the policy name, not a section path.
- Sample section paths are not required to differ from the handbook's. The policy-name check makes collisions harmless.
- 5.1's evals will face the same crowding. That is noted in PROGRESS.md's 4.3 line for 5.1 to decide.

## Constraints

- Stack is locked (STACK.md): reportlab and Docling only, no new dependencies.
- `src/` is untouched, so the branch skips the clean-code review step.

## Left to the builder (marked as my calls)

- The exact wording, section numbering and table contents of each policy, within the "must cover" list above.
- How the PDFs lay out the title.
- The e2e questions and which section path the unit test checks per policy.
- How `make ingest-samples` loops (a shell loop in the recipe is enough).
