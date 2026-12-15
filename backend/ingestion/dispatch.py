from __future__ import annotations

"""Asks GitHub to start the ingestion workflow now instead of at its next scheduled run.

Needs a fine-grained token with "Actions: write" on this one repository:
https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event
"""

import logging
import os
import re

import httpx

logger = logging.getLogger(__name__)

WORKFLOW = 'ingest.yml'
_REPO = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')


def dispatch_workflow() -> bool:
    """True when GitHub accepted. Never raises: the next scheduled run finds the book anyway."""
    token = os.environ.get('GITHUB_DISPATCH_TOKEN', '').strip()
    repo = os.environ.get('GITHUB_DISPATCH_REPO', '').strip()
    if not token or not _REPO.match(repo):
        return False
    try:
        response = httpx.post(
            f'https://api.github.com/repos/{repo}/actions/workflows/{WORKFLOW}/dispatches',
            json={'ref': os.environ.get('GITHUB_DISPATCH_REF', '').strip() or 'main'},
            headers={
                'Accept': 'application/vnd.github+json',
                'Authorization': f'Bearer {token}',
                'X-GitHub-Api-Version': '2022-11-28',
            },
            timeout=10,
        )
    except Exception as exc:  # the message could hold the request, so only its type is logged
        logger.warning('Could not reach GitHub to start ingestion (%s)', type(exc).__name__)
        return False
    if response.status_code not in {200, 204}:
        logger.warning('GitHub did not start ingestion (status %d)', response.status_code)
        return False
    return True
