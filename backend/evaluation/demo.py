"""A tiny offline library so the harness can be tried with no keys and no databases.

The "vector" arm here is the app's in-memory keyword-overlap search, not real
embeddings, and the graph is built by a glossary matcher instead of DeepSeek.
The numbers prove the plumbing works. They say nothing about your real books.
"""

from __future__ import annotations

import re

from data.graph_memory import MemoryGraph
from knowledge_graph.adapter import KnowledgeGraphAdapter

INTRO = [
    'The mean of a sample is the sum of the observations divided by n. Variance measures how far observations '
    'spread around the mean. The standard deviation is the square root of the variance and is in the original units.',
    'A sampling distribution describes how a statistic such as the mean varies from one sample to the next. '
    'The standard error is the standard deviation of that sampling distribution.',
    'The central limit theorem says the sampling distribution of the mean approaches a normal distribution as the '
    'sample size grows, even when the data are skewed. This justifies using the normal distribution to build a '
    'confidence interval.',
    'A confidence interval for the mean is the sample mean plus or minus a multiple of the standard error. '
    'A 95 percent confidence interval means the procedure captures the true mean in about 95 percent of repeated samples.',
    'A p-value is the probability, assuming the null hypothesis is true, of a result at least as extreme as the one '
    'observed. A small p-value is evidence against the null hypothesis. It is not the probability that the null '
    'hypothesis is true.',
    'Cross-validation estimates prediction error by repeatedly holding out part of the data. It guards against '
    'overfitting by testing a model on observations it did not see while fitting.',
]

REGRESSION = [
    'Linear regression fits a line by least squares, choosing coefficients that minimise the sum of squared residuals. '
    'Residuals are the gaps between observed and fitted values.',
    'When predictors are highly correlated, multicollinearity inflates the variance of the least squares '
    'coefficients. Estimates become unstable and standard errors grow large.',
    'Ridge regression adds a penalty on the squared size of the coefficients. This regularization shrinks '
    'coefficients toward zero and trades a little bias for a large drop in variance, which helps when '
    'multicollinearity is present.',
    'The lasso penalizes the absolute size of the coefficients, which can set some exactly to zero. Unlike ridge '
    'regression, the lasso performs variable selection as part of regularization.',
    'The strength of the penalty is usually chosen by cross-validation. Too little regularization leaves '
    'overfitting in place. Too much adds bias.',
    'Standard errors for regression coefficients feed confidence intervals and p-values, just as for a sample mean, '
    'but they assume the residuals have constant variance.',
]

BOOKS = {'Intro Statistics': INTRO, 'Regression Notes': REGRESSION}

GLOSSARY = [
    'variance', 'standard deviation', 'mean', 'sampling distribution', 'standard error', 'central limit theorem',
    'normal distribution', 'confidence interval', 'p-value', 'null hypothesis', 'cross-validation', 'overfitting',
    'linear regression', 'least squares', 'residual', 'multicollinearity', 'ridge regression', 'lasso',
    'regularization', 'bias',
]


class GlossaryExtractor:
    """Finds glossary terms on a page and links terms that share a sentence."""

    def extract(self, text: str, title: str = '') -> dict:
        sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]
        found: list[str] = []
        relationships = []
        for sentence in sentences:
            lowered = sentence.lower()
            terms = [t for t in GLOSSARY if re.search(r'(?<![a-z])' + re.escape(t) + r's?(?![a-z])', lowered)]
            for term in terms:
                if term not in found:
                    found.append(term)
            for left, right in zip(terms, terms[1:]):
                relationships.append(
                    {'source': left, 'target': right, 'type': 'RELATED_TO', 'evidence': sentence[:160]}
                )
        return {
            'entities': [{'name': term, 'type': 'concept', 'description': ''} for term in found],
            'relationships': relationships,
        }


async def build_demo_library() -> KnowledgeGraphAdapter:
    """Load the demo books into the in-memory store and graph. Returns the graph adapter."""
    from data import memory
    from data.chunks import remember_chunks
    from data.documents import create_document, update_document_status
    from knowledge_graph.service import set_kg_adapter

    memory.reset()
    adapter = KnowledgeGraphAdapter(MemoryGraph(), extractor=GlossaryExtractor())
    for title, pages in BOOKS.items():
        document_id = await create_document(title=title, status='processing')
        chunks = [
            {
                'chunk_id': f'{document_id}-p{number}',
                'document_id': document_id,
                'page_number': number,
                'content': text,
            }
            for number, text in enumerate(pages, start=1)
        ]
        remember_chunks(document_id, chunks)
        for number, text in enumerate(pages, start=1):
            adapter.extract_and_store(text, document_id, number)
        await update_document_status(document_id, status='ready', total_pages=len(pages))
    set_kg_adapter(adapter)
    return adapter
