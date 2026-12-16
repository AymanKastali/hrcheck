<!-- markdownlint-disable MD013 -->

# hrcheck (HR Policy Assistant): Final Stack

Status: **locked** on 2026-12-15. Changes are allowed only through the pre-agreed fallbacks in section 6.

Changed on 2026-12-16: reranker switched to its §6 fallback, and both TEI services capped at 1024-token batches, after measuring them on the laptop (task 1.3; see [TEI settings](#tei-settings)).

## 1. The product

An assistant that answers questions **only from the company's own HR policies**.

- Every sentence in an answer carries a citation: document, section, page and exact quote.
- If no source supports an answer, it says **"not covered in your HR policies"** instead of guessing.
- Answers match the person asking: chunks are tagged with country and employee group and filtered by the user's profile. If the profile is missing, the assistant asks instead of guessing.
- **Policy conflict check:** flags HR documents that contradict each other (e.g. the handbook says 20 days of leave, the leave policy says 22), citing both.
- Every answer ends with "for your specific case, contact HR".

**v1 users:**
- Employees asking about their own situation.
- The HR team, which answers the same questions every day.

**v1 documents** (English, text PDF or DOCX, one country's policies):
- Employee handbook and code of conduct.
- Leave and holidays, parental leave, sick leave.
- Benefits, working hours and overtime, remote and hybrid work.
- Expenses and travel.
- Performance reviews, disciplinary and grievance procedures, onboarding.

**Never indexed:** personnel files, salaries, or any record about an individual employee. Policies only.

**v1 success targets** (measured on our own set of ~150 HR questions written from real handbooks, including questions that should be refused):

| Metric | Target |
| --- | --- |
| Citations correct | ≥ 90% |
| Correct refusals | ≥ 95% |
| Time per question | ≤ 25 s on the laptop |

**Out of scope for v1:** other departments' policies, more than one country, personal employee data, scanned documents, writing or editing policies, presenting answers as legal advice, MCP.

## 2. Selection rule

For each slot, pick **the option most recommended across 2026 sources**. Only if that option breaks a hard constraint below does the most recommended option that fits win.

| Hard constraint | What it means |
| --- | --- |
| Self-hosted | No hosted LLM APIs. Every model runs locally, including the eval grader |
| Python | No JavaScript frontend |
| Runs on the dev laptop | i7-13620H (16 threads), 30 GB RAM, RTX 4070 Laptop with 8 GB of GPU memory (VRAM) |
| Fully Dockerized | Docker Compose on the **native Docker Engine**, not Docker Desktop |
| English-only documents | English-only models are fine |
| Learn LangChain | Use LangChain's standard interfaces where they fit |

## 3. How answers are kept grounded

1. The LLM returns JSON (enforced by a Pydantic schema) in which every sentence has the ID of the chunk it cites and the exact quote it relies on.
2. **Quote match** (plain code): the quote must appear word for word, after normalizing whitespace, in the cited chunk. If not, the sentence is dropped.
3. **Support check** (HHEM-2.1-Open): a small model scores whether the quote actually supports the sentence. If it doesn't, the sentence is dropped.
4. If no sentence survives, the assistant refuses.

The LLM drafts; deterministic code decides what reaches the user.

## 4. The stack

| Category | Role | Pick | Container | Runs on | Port | Memory limit |
| --- | --- | --- | --- | --- | --- | --- |
| Models | Model server | Ollama | `ollama` (`ollama/ollama:0.40.22`) | GPU | internal | 4 GB |
| Models | Answer LLM | `qwen3.5:9b` (4-bit), 8k context | `ollama` | GPU (~7 GB) | — | shared |
| Models | Eval grader | `gemma3:4b`, loaded only while evals run | `ollama` | GPU | — | shared |
| Models | Embeddings | `BAAI/bge-m3` | `embed` (`text-embeddings-inference:cpu-1.9.4`) | CPU | internal | 2.5 GB |
| Models | Reranker | `Alibaba-NLP/gte-reranker-modernbert-base`, reranks top 20 → keeps 6 | `rerank` (`text-embeddings-inference:cpu-1.9.4`) | CPU | internal | 2.5 GB |
| Models | Citation check | Exact quote match + HHEM-2.1-Open (`vectara/hallucination_evaluation_model`) via `transformers` | `api` | CPU | — | in api |
| Ingestion | PDF parsing | Docling, OCR off by default | `worker` | CPU | — | 4 GB |
| Ingestion | Section splitting | Own code on Docling's document tree; each chunk tagged with policy, version, effective date, country, employee group and section path | `worker` | CPU | — | in worker |
| Ingestion | Background jobs | Celery | `worker` | CPU | — | in worker |
| Ingestion | Job broker | Redis (`redis:8.6`), shared with Langfuse | `redis` | CPU | internal | 512 MB |
| Storage | Database, vectors, keyword search | Postgres + pgvector (`pgvector/pgvector:1.0.0-pg18`); vector and keyword results merged by rank (Reciprocal Rank Fusion). Also hosts Langfuse's database | `postgres` | CPU | internal | 1 GB |
| Storage | Schema changes | SQLAlchemy 2.0 + Alembic | `migrate` (runs once) | CPU | — | — |
| Agent | Agent loop | LangGraph, at most 4 LLM calls per question | `api` | CPU | — | in api |
| Agent | Model interface | LangChain `ChatOllama` (`langchain-ollama`) + `with_structured_output()` + Pydantic v2 | `api` | CPU | — | in api |
| Agent | Search | Own hybrid SQL search wrapped as a LangChain `BaseRetriever`, filtered by the user's country and employee group | `api` | CPU | — | in api |
| Agent | Agent tools | LangChain `@tool` functions (`search_policies`, `get_section`) run by LangGraph's `ToolNode` | `api` | CPU | — | in api |
| Agent | Grounding | Quote match → HHEM → keep, drop or refuse (plain, tested functions) | `api` | CPU | — | in api |
| Agent | Policy conflict check | Flags HR documents that contradict each other, citing both | `api` | CPU | — | in api |
| Interface | API | FastAPI | `api` | CPU | `127.0.0.1:8000` | 2 GB |
| Interface | UI | Streamlit + `streamlit-pdf-viewer` | `ui` | CPU | `127.0.0.1:8501` | 512 MB |
| Quality | Tracing, latency, cost | Langfuse (`langfuse/langfuse:4.95` + `langfuse/langfuse-worker:4.95`) | `langfuse`, `langfuse-worker` | CPU | `127.0.0.1:3000` | 1 GB + 1 GB |
| Quality | Langfuse analytics store | ClickHouse (`clickhouse/clickhouse-server:26.11.13.2`) | `clickhouse` | CPU | internal | 2 GB |
| Quality | Langfuse file store | MinIO (`cgr.dev/chainguard/minio`) | `minio` | CPU | internal | 512 MB |
| Quality | Evals | pytest + DeepEval on our own ~150 HR questions, plus citation and refusal tests | `evals` (on demand) | CPU + GPU | — | 1 GB |
| Docker | Engine | Native Docker Engine (`docker context use default`), Docker Desktop off | — | — | — | — |
| Docker | Orchestration | Docker Compose with health checks and `depends_on` conditions | — | — | — | — |
| Docker | App image | One multi-stage uv Dockerfile shared by `api`, `worker`, `ui`, `migrate`, `evals` | — | — | — | — |
| Docker | Volumes | `ollama-models`, `pg-data`, `hf-cache`, `clickhouse-data`, `minio-data`, `uploads` | — | — | — | — |
| Tooling | Code quality | uv, ruff, ty, pytest | app image | — | — | — |

**Budget:** about 7.5 of 8 GB VRAM (including ~0.4 GB used by the desktop). Memory limits total about 22.5 GB; expected real use is 10–12 GB of the ~20 GB free. Close heavy apps while ingesting.

### Ollama settings

```bash
OLLAMA_MAX_LOADED_MODELS=1   # never hold two LLMs in GPU memory
OLLAMA_NUM_PARALLEL=1        # one request at a time
OLLAMA_KEEP_ALIVE=5m         # free the GPU when idle
OLLAMA_FLASH_ATTENTION=1     # lower memory use for the context window
OLLAMA_KV_CACHE_TYPE=q8_0    # halves context memory
```

### TEI settings

```bash
MAX_BATCH_TOKENS=1024      # TEI warms up with a full batch; the default 16384 needs ~14 GB of RAM per container
TOKENIZATION_WORKERS=2     # default is one per CPU thread, each with its own tokenizer in memory
```

Measured on the laptop (task 1.3), 20 sections of ~560 tokens:

| Model | Memory | Rerank 20 sections |
| --- | --- | --- |
| `bge-m3` | 1.9 GB | — |
| `bge-reranker-v2-m3` | 2.8 GB | 50 s: twice the whole 25 s budget |
| `gte-reranker-modernbert-base` | 1.1 GB | 9 s |

Longer inputs are cut at 1024 tokens, so sections stay under ~900 tokens (room for the question when reranking).

### GPU and memory limits in Compose

```yaml
ollama:
  image: ollama/ollama:0.40.22
  volumes: [ollama-models:/root/.ollama]
  deploy:
    resources:
      limits: { memory: 4g }
      reservations:
        devices: [{ driver: nvidia, count: 1, capabilities: [gpu] }]
```

Ports are bound to `127.0.0.1` only; everything else is reachable only on the internal Compose network. HHEM loads with `trust_remote_code`, so pin its model revision.

## 5. Why each pick: the recommendation signal

Evidence key:
- 🟢 measured on the dev laptop
- 🔵 benchmark, survey, paper or official docs
- 🟡 vendor or blog source, possibly biased

| Slot | Pick | Recommendation signal | Runner-up | Evidence |
| --- | --- | --- | --- | --- |
| Model server | Ollama | The default for local use; recommended in **80%** (67/84) of AI-search answers about local LLM tools | vLLM: the production default, but it needs the whole model in VRAM and is built for many concurrent users | 🟡 |
| Answer LLM | `qwen3.5:9b` | Named the **best-supported pick for 8 GB GPUs**; full GPU offload reported up to **24k** context on 8 GB. Qwen is the most recommended open family for self-hosted RAG (Qwen3-8B: **4.8%** hallucination on Vectara's leaderboard) | `qwen3:8b` | 🟡 |
| Embeddings | `bge-m3` | Called **the strongest general-purpose self-hostable embedding model of 2026**; **8,192**-token context | Qwen3-Embedding (most cited, but the 8B version is too big for the CPU) | 🟡 |
| Reranker | `bge-reranker-v2-m3`, replaced by `gte-reranker-modernbert-base` (§6, measured too slow on CPU) | Called **"the right default for most teams in 2026"** and **"the best CPU-friendly default"**; MIT licence | Qwen3-Reranker (GPU only, not supported by TEI) | 🟡 |
| Embedding server | TEI | Hugging Face's official server for embeddings and rerankers | Loading models inside each Python container | 🔵 |
| Citation check | HHEM-2.1-Open | The open model behind **Vectara's hallucination leaderboard**, the most cited RAG faithfulness benchmark. **110M** params, **< 600 MB** RAM, Apache 2.0 | AlignScore-large (**355M**), similar scores | 🔵 |
| PDF parsing | Docling | **"Pick Docling first for RAG"**; the best general-purpose open-source parser. **0.877** vs Marker **0.861**; tables **83%** vs Unstructured **71%** | LlamaParse (cloud only) | 🟡 |
| Database | Postgres | **55.6%**, the #1 database (Stack Overflow 2025) | MySQL | 🔵 |
| Vector search | pgvector | **41.2%** enterprise share, #1; the default under **10M** chunks | Qdrant | 🔵 |
| Background jobs | Celery + Redis | The standard Python task queue; Redis is shared with Langfuse | arq, RQ | 🔵 |
| Agent framework | LangGraph | ~**61M** downloads per month; the production default for agents; LangChain 1.0 agents run on it | CrewAI | 🔵 |
| LLM framework | LangChain | Listed in **25%** of AI-engineer job postings, more than any other framework | LlamaIndex | 🔵 |
| API | FastAPI | **38%** of Python web developers, #1 | Django **35%** | 🔵 |
| UI | Streamlit | **7.3M** downloads per week, **45.2k** stars; the default for AI prototypes and internal tools | Gradio **3.8M**/week | 🔵 |
| Tracing | Langfuse | The most-cited **open-source, self-hostable** LLM observability tool; acquired by ClickHouse in Jan 2026 | Arize Phoenix | 🟡 |
| Evals | DeepEval | ~**19k** stars, active (Oct 2026 release); **87%** of teams run evals | Ragas (no commits since Feb 2026) | 🟡 |
| Docker engine | Native engine | **16** CPUs, **31 GB**, GPU tested inside a container | Docker Desktop: **7.75 GB**, **no GPU** on Linux | 🟢 |
| Packages | uv | **43%**, fastest-growing (2 years old) | venv | 🔵 |
| Lint and format | ruff | **43%**, #1 | Black **25%** | 🔵 |
| Type checker | ty | **1.0 stable** (Dec 2026); **95%** typing conformance vs mypy **57%**; default at OpenAI | mypy | 🔵 |

## 6. Pre-agreed fallbacks (the only allowed changes)

| If week-1 test shows… | Switch to |
| --- | --- |
| `qwen3.5:9b` doesn't fit fully on the GPU or is too slow | `qwen3:8b` |
| `bge-reranker-v2-m3` is too slow on CPU for the 25 s per-question target | `gte-reranker-modernbert-base` (**applied 2026-12-16**) |
| `bge-m3` ingestion is too slow on CPU | `gte-modernbert-base` |
| The Langfuse stack pushes real RAM use above ~14 GB | Arize Phoenix |

## 7. Week-1 checks

- [ ] `qwen3.5:9b`: confirm it fits fully on the GPU (`ollama ps` shows 100% GPU) and measure hallucination and refusal rates on the eval set
- [ ] Time `gte-reranker-modernbert-base` on 20 real policy sections; if it takes too much of the 25 s, rerank fewer than 20
- [ ] Confirm the `gemma3:4b` tag and pin the Langfuse image versions (TEI pinned to `cpu-1.9.4`)
- [ ] Measure real memory with `docker stats` and tune the limits

## 8. Build order

1. Docker Compose: `ollama`, `embed`, `rerank`, `postgres`, `redis`, `migrate`
2. Ingestion: Docling, section splitting, embeddings, Celery worker
3. Hybrid search and reranking, wrapped as a LangChain retriever
4. Grounding with refusals
5. Write the HR question set; run evals in CI
6. LangGraph agent loop with LangChain tools and cross-reference following
7. Policy conflict check
8. Streamlit UI with jump-to-citation
9. Langfuse tracing

## Sources

- [Amplify Partners – 2026 AI Engineering Report](https://www.amplifypartners.com/blog-posts/the-2026-ai-engineering-report)
- [Code Ninety – Enterprise AI Stack Benchmarks 2026](https://codeninety.com/research/enterprise-ai-stack-build-buy-rag-2026)
- [AI Engineer skills in job postings (InterviewStack)](https://interviewstack.io/blog/ai-engineer-skills-companies-want-2026)
- [Ollama Qwen: which model fits 8GB to 64GB (AgenticWire)](https://www.agenticwire.news/article/ollama-qwen)
- [Run Qwen3.5 locally (LocalAIMaster)](https://localaimaster.com/blog/qwen3-5-local-setup)
- [Best Ollama models for 8GB VRAM (OllamaLab)](https://ollamalab.com/posts/best-ollama-models-for-8gb-vram/)
- [Best Local LLM for RAG 2026 – Vectara leaderboard figures (VDF)](https://vdf.ai/blog/best-local-llm-for-rag/)
- [Self-Hosted RAG architecture – BGE-M3 (Tensoria)](https://tensoria.fr/en/blog/self-hosted-rag-architecture)
- [Local LLM tools findings, Nov 2026 (Markaicode)](https://markaicode.com/findings/2026-12-02-local-llm-ollama-vllm-llamacpp/)
- [vLLM vs Ollama vs LM Studio 2026 (Codersera)](https://codersera.com/blog/vllm-vs-ollama-vs-lm-studio-production-2026/)
- [Reranking engines in production RAG (LLMs Blog)](https://www.llms.blog/posts/reranking-engines-in-production-rag-comparing-bge-reranker-qwen3-reranker-cohere-rerank-jina-colbert-and-flashrank-architecture-latency-quality-and-self-hosted-economics)
- [Rerank model comparison 2026 (reranker.uk)](https://reranker.uk/models/)
- [Best open-source embedding and reranker models 2026 (BuilderAI)](https://builderai.tools/blog/best-open-source-embedding-models-2026)
- [Nostrano reranker CPU timings (arXiv 2612.08384)](https://arxiv.org/pdf/2612.08384)
- [TEI supported models](https://huggingface.co/docs/text-embeddings-inference/supported_models)
- [HHEM-2.1-Open model card](https://huggingface.co/vectara/hallucination_evaluation_model)
- [Benchmarking LLM Faithfulness in RAG – HHEM (Vectara, arXiv)](https://arxiv.org/pdf/2505.04847)
- [Pick Docling first for RAG (Beri)](https://www.beri.net/article/llamaparse-vs-docling-vs-reducto-vs-unstructured-pdf-parsing-rag-2026)
- [pdfmux vs LlamaParse vs Docling vs Unstructured (DEV)](https://dev.to/nameetp/pdfmux-vs-llamaparse-vs-docling-vs-unstructured-which-pdf-extractor-for-rag-in-2026-3agj)
- [Unstructured vs LlamaParse vs Docling (Kanopy Labs)](https://kanopylabs.com/blog/unstructured-vs-llamaparse-vs-docling-document-parsing)
- [PostgreSQL 55.6% adoption (ByteIota)](https://byteiota.com/postgresql-hits-55-6-adoption-beats-mysql-31-in-2026/)
- [Vector DB trade matrix 2026 (DEV)](https://dev.to/gabrielanhaia/vector-db-choice-2026-pgvector-vs-qdrant-vs-pinecone-vs-weaviate-the-real-trade-matrix-166o)
- [LangGraph downloads (pepy.tech)](https://pepy.tech/project/langgraph)
- [LangChain 1.0 history (LangChain docs)](https://github.com/langchain-ai/docs/blob/main/src/oss/langchain/philosophy.mdx)
- [Agent framework comparison 2026 (Cordum)](https://cordum.io/blog/ai-agent-frameworks-comparison)
- [LangChain State of Agent Engineering](https://langchain.com/state-of-agent-engineering)
- [Most popular Python frameworks 2025 (JetBrains)](https://blog.jetbrains.com/pycharm/2025/09/the-most-popular-python-frameworks-and-libraries-in-2025-2/)
- [Streamlit vs Gradio (Modern Data Tools)](https://www.modern-datatools.com/compare/streamlit-vs-gradio)
- [LLM observability tools compared 2026 (MarkTechPost)](https://www.marktechpost.com/2026/08/09/top-llm-observability-and-evaluation-platforms-in-2026-langfuse-langsmith-braintrust-arize-and-more-compared/)
- [Langfuse vs LangSmith vs Phoenix vs Braintrust (DEV)](https://dev.to/gabrielanhaia/langfuse-vs-langsmith-vs-phoenix-vs-braintrust-the-honest-2026-comparison-253p)
- [Best open-source eval frameworks 2026 (FutureAGI)](https://futureagi.com/blog/best-open-source-eval-frameworks-2026)
- [Ragas alternatives 2026 (FutureAGI)](https://futureagi.com/blog/ragas-alternatives-2026/)
- [State of Django 2026 – uv and Ruff (JetBrains)](https://blog.jetbrains.com/pycharm/2026/08/the-state-of-django-2026-boring-is-so-back/)
- [ty 1.0 release (Simon Willison)](https://simonwillison.net/2026/Dec/1/ty/)
