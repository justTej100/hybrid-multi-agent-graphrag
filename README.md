# OpenBook

**An AI tutor that teaches from your own textbooks, shows how their ideas connect, and cites the page behind every claim.**

[![Tests](https://github.com/justTej100/hybrid-multi-agent-graphrag/actions/workflows/tests.yml/badge.svg)](https://github.com/justTej100/hybrid-multi-agent-graphrag/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square&logoColor=white)
![React](https://img.shields.io/badge/React_19-61DAFB?style=flat-square&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL_+_pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Cloudflare](https://img.shields.io/badge/Cloudflare_Workers-F38020?style=flat-square&logo=cloudflare&logoColor=white)

OpenBook turns a set of PDF textbooks into a searchable library and a knowledge graph. A pipeline of AI agents then tutors students through the material with questions and hints, and checks each answer against the source pages before showing it.

![The knowledge graph, with one concept open](docs/ui/screenshots/04-graph-concept.png)

[Screenshots](docs/ui/README.md#screenshots) · [Architecture](docs/README.md) · [Design decisions](docs/design-decisions.md) · [Setup](docs/setup.md) · [Hosting](docs/hosting.md)

## Highlights

- **Hybrid GraphRAG.** Vector search and knowledge graph search run separately or together, merged with reciprocal rank fusion and refined by a reranking model. Questions that need several facts are split into smaller searches.
- **Multi-agent pipeline.** Four LangGraph agents refine the question, search, write and check. A rejected draft goes back to the writer with the reasons.
- **Socratic tutoring.** A planner picks the next teaching move, and a separate check stops replies that give the answer away.
- **Page-level citations.** Code, not the model, confirms that each cited page was among the pages retrieved from that book.
- **Fault-tolerant ingestion.** A Postgres queue with one row per page and time-limited claims lets an interrupted book resume where it stopped, with no separate message broker.
- **Technical textbooks.** Equations become LaTeX, figures and tables are extracted, and printed exercises are paired with their solutions.
- **Built for free-tier hosting.** Daily budgets, rotating API keys and model fallbacks keep usage within free limits.

## How it works

```mermaid
flowchart LR
    Browser["React app"] --> Edge["Cloudflare Worker"]
    Edge --> API["FastAPI + LangGraph"]
    API --> DB[("Supabase<br/>Postgres + pgvector")]
    API --> Models["Gemini, DeepSeek,<br/>Workers AI"]
    API -- "starts" --> Job["GitHub Actions<br/>ingestion worker"]
    Job --> DB
    Job --> Models
```

**When a book is added**, a worker extracts the text of each page, reads equations and figures, splits the text into chunks, embeds them, and links the concepts it finds into a graph shared by all books.

**When a student asks a question**, it passes through four agents:

| Agent | Role |
|---|---|
| **Refiner** | Makes the question clear, and splits it when it needs several facts |
| **Query** | Searches by vector, graph or both, then reranks the results |
| **Response** | Writes an answer, quiz, flashcards or the next tutoring move |
| **Evaluator** | Checks citations, grounding and leaked answers, and sends weak drafts back |

## Tech stack

| Area | Tools |
|---|---|
| **Backend** | Python 3.12, FastAPI, LangGraph, LangChain, Pydantic |
| **Frontend** | React 19, TypeScript, Vite, KaTeX, PDF.js |
| **Data** | PostgreSQL, pgvector (HNSW), Supabase Storage |
| **AI** | Gemini, DeepSeek, BGE embeddings and reranking on Cloudflare Workers AI, MinerU |
| **Infrastructure** | Cloudflare Workers, Render, GitHub Actions, Docker |

## Engineering

- **Testing.** 940 automated tests cover units, API routes, the frontend and a real Postgres database. CI works out what each change can affect and runs only those tests.
- **Security.** Google sign-in, signed cookies, row-level security, a strict content security policy, per-visitor rate limits, and dependencies pinned by hash.
- **Performance.** Batched queries, parallel searches and split code cut graph search from 806 to 238 ms on a test library, and the first JavaScript download from 255 to 82 kB. [What changed and how it was measured](docs/design-decisions.md#35-make-it-faster-by-asking-less-often-not-by-adding-a-cache-server).
- **Evaluation.** A built-in [benchmark](backend/evaluation/README.md) compares vector, graph and hybrid search using the same retrieval code as the tutor. Results on full textbooks are not published yet.
- **Documentation.** Each major choice is [recorded](docs/design-decisions.md) with its reasons, its costs and when to revisit it.

## Quick start

You need Python 3.12+, Node 22.22.2+, a Google OAuth client and a free Gemini API key. [Setup](docs/setup.md) explains where to get each key.

```bash
git clone https://github.com/justTej100/hybrid-multi-agent-graphrag.git
cd hybrid-multi-agent-graphrag
cp .env.example .env

python -m venv .venv
source .venv/bin/activate
pip install --require-hashes -r backend/requirements-lock.txt

cd frontend && npm ci && npm run build && cd ..
uvicorn api.main:app --app-dir backend --port 8000
```

On Windows, activate the environment with `.venv\Scripts\activate`. Fill in `.env`, then open http://localhost:8000. To look around without any setup, download [docs/ui/index.html](docs/ui/index.html) and open it in a browser. It is the real interface on sample data.

## Project structure

```
backend/      API, agents, retrieval, knowledge graph, ingestion and evaluation
frontend/     React app and Cloudflare Worker
database/     PostgreSQL schema
tests/        Unit, API, integration and frontend tests
docs/         Architecture, design decisions, setup and hosting
```

## Roadmap

- Public deployment on the free hosting stack
- Mastery tracking for each concept, shown on the graph
- Spaced review and a daily study plan
- Published benchmark results on full textbooks

## Research

The search design draws on two studies of when graphs help retrieval: [RAG vs. GraphRAG](https://doi.org/10.1145/3770855.3817575) (Han et al., KDD 2026) and [Do We Still Need GraphRAG?](https://arxiv.org/abs/2604.09666) (Fan et al., 2026 preprint). [Research and sources](docs/research.md) covers what they support here, their limits, and the work on AI tutoring behind the project.

## License

Released under the [MIT License](LICENSE). Equations, figures and tables are read with [MinerU](https://github.com/opendatalab/MinerU), used unchanged under its [own license](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md).
