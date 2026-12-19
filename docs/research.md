# Research and sources

Why the roadmap leans on the knowledge graph as a map of what you know, not just as a search index. Strong models with plain vector search already answer most textbook questions, so the graph's lasting value is tracking mastery per concept, ordering what to learn next by prerequisites, and keeping answers grounded in your own books.

## AI tutoring evidence

- [Kestin et al., AI tutoring RCT in physics (Scientific Reports, 2025)](https://pmc.ncbi.nlm.nih.gov/articles/PMC12179260/): a structured AI tutor more than doubled median learning gains compared with in-class active learning (N = 194).
- [AI tutors in Nigeria (VoxDev)](https://www.voxdev.org/topic/education/how-ai-tutors-improved-learning-nigeria): large gains when the model sits inside a structured programme with clear guardrails and teacher facilitation.
- [LearnLM tutoring study (Google)](https://services.google.com/fh/files/misc/learnlm_oct26.pdf): in a small supervised trial, students tutored by the model did at least as well as those with human tutors.
- [A larger AI-tutor trial (arXiv 2512.23633)](https://arxiv.org/abs/2512.23633v1): with 1,179 students, tutored students scored about the same as students doing static practice. A reminder that design matters more than the model.
- [What the research shows about generative AI in tutoring (Brookings)](https://brookings.edu/articles/what-the-research-shows-about-generative-ai-in-tutoring): claims of benefit have outpaced high-quality evidence.

## RAG and GraphRAG

Two papers are evidence and inspiration for how OpenBook searches. The first:

> Haoyu Han, Li Ma, Yu Wang, Harry Shomer, Kai Guo, Yongjia Lei, Zhisheng Qi, Zhigang Hua, Bo Long, Hui Liu, Charu Aggarwal, Jiliang Tang. "RAG vs. GraphRAG: A Systematic Evaluation and Key Insights." KDD '26, August 2026. [doi.org/10.1145/3770855.3817575](https://doi.org/10.1145/3770855.3817575) ([code](https://github.com/haoyuhan1/RAGvsGraphRAG))

What it supports here:

- **Each kind of search has its strength.** Normal RAG did better on single-fact questions (F1 64.8 against 63.0 for the best graph method, on NQ). Graph-guided retrieval did better on questions that need several steps (HippoRAG2 against RAG: F1 63.0 to 60.0 on HotpotQA, accuracy 70.3 to 67.0 on MultiHop-RAG).
- **Combining them usually does best** for question answering, which is why the app has a hybrid mode. Ours is similar, not the same: it merges two rankings of pages, while the paper's Integration gives the model both contexts.
- **Searching only graph triplets does poorly** (41.2 on MultiHop-RAG), which is why our graph points to pages and the model reads the original text.

These are the paper's results on news, Wikipedia-style and novel datasets. They are not measurements of OpenBook or of textbooks, and OpenBook does not implement HippoRAG2. The [benchmark](../backend/evaluation/README.md) is there to measure our own.

The second, a preprint:

> Dongzhe Fan, Zheyi Xue, Siyuan Liu, Qiaoyu Tan. "Do We Still Need GraphRAG? Benchmarking RAG and GraphRAG for Agentic Search Systems." arXiv:2604.09666, April 2026. [arxiv.org/abs/2604.09666](https://arxiv.org/abs/2604.09666)

What it supports here:

- **Graphs help mainly on multi-hop questions**, the ones where one fact leads to the next.
- **Plain search is competitive on simple questions**, so those stay a single search.
- **Repeated search with question splitting narrows only part of the gap.** That is why OpenBook splits questions and still keeps the graph.

Read the size of the gap with care. The paper's plain search went through a full 2018 copy of Wikipedia, while its graphs were built from the passages that came with each question, which is a much easier place to look. Its gap of about 27 points is probably overstated; Han et al. found about 3.

OpenBook implements neither HippoRAG2 nor LinearRAG. The optional [graph without a model](design-decisions.md#30-a-graph-without-a-model-as-an-option) borrows one idea from [LinearRAG (Zhuang et al., arXiv 2510.10114)](https://arxiv.org/abs/2510.10114): linking concepts by where they appear instead of asking a model.

## Knowledge graphs, prerequisites and mastery

- [SHAPE: safety, helpfulness and pedagogy for educational LLMs (arXiv 2604.22134)](https://arxiv.org/pdf/2604.22134): a prerequisite graph with per-student mastery decides when a tutor should guide and when it should answer.
- [Recursive prerequisite knowledge tracing (arXiv 2508.11892)](https://arxiv.org/html/2508.11892v2): an LLM traces prerequisites back to the edge of what the learner knows.
- [Auto-HKG and CG-RAG (arXiv 2602.00020)](https://arxiv.org/pdf/2602.00020v2): an LLM builds a hierarchical concept graph and uses mastery vectors to write personalised exercises.
- [GraphMASAL: graph-based multi-agent adaptive learning (arXiv 2511.11035)](https://arxiv.org/pdf/2511.11035): multi-agent tutoring over a physics prerequisite graph.
- [Personalization of an AI tutor based on knowledge graphs (MIT thesis)](https://dspace.mit.edu/entities/publication/09818b7e-7d3b-4a51-b5bf-79920f642ece): a weighted student graph for an intro programming tutor.
- [AI knowledge graph for SQL learning (ASEE)](https://peer.asee.org/wip-ai-powered-knowledge-graph-system-for-personalizedsql-learning-and-adaptive-feedback-in-database-systemseducation.pdf): mapping student errors onto a prerequisite-aware course graph.

## Retrieval practice and spaced review

- [LLM-generated retrieval practice questions in data science courses (arXiv 2507.05629)](https://arxiv.org/html/2507.05629v2): quiz accuracy of about 89% with generated practice, against 73% without. Generated questions still need checking.

## Reading PDFs

- [MinerU](https://github.com/opendatalab/MinerU) reads equations, figures and tables when books are processed. This app uses it unchanged, under the [MinerU Open Source License](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md), which asks online services to say so.

## Hosting limits

Checked December 2026; free tiers change, so confirm before relying on them; free tiers change, so confirm before relying on them.

- [Supabase pricing](https://supabase.com/pricing) and [free-tier details](https://park23.io/insights/supabase-free-tier-limits/)
- [Neo4j AuraDB Free](https://neo4j.com/free-graph-database/) and [Aura quotas](https://neo4j.com/docs/aura/quotas-and-limits/)
- [State of free hosting 2026](https://snapdeploy.dev/state-of-free-hosting) and [free-tier limits for side projects](https://dev.to/octave_nkurunziza_afb0512/free-tier-hosting-for-side-projects-in-2026-real-limits-6ab)

## Example library: Applied Statistics

This project was scoped down to test against six canonical statistics texts because they overlap enough to make cross-document questions relevant.

| Book | Authors | Edition |
|---|---|---|
| Generalized Linear Models with Examples in R | Dunn & Smyth | 1st (2018) |
| Mixed Effects Models and Extensions in Ecology with R | Zuur et al. | 1st (2009) |
| Survival Analysis | Klein & Moeschberger | 2nd (2003) |
| The Elements of Statistical Learning | Hastie, Tibshirani & Friedman | 2nd (2009) |
| Bootstrap Methods With Applications in R | Dikta & Scheer | 1st (2021) |
| Statistical Rethinking | McElreath | 2nd (2019) |

A question like "how does bootstrap resampling substitute for asymptotic inference across these texts" pulls from multiple books at once.
