from __future__ import annotations

"""The kinds of link the graph may hold, with the meaning the extractor is given for each.

Chosen to fit any textbook, from biology to databases. Anything else the model
invents is dropped, so the graph keeps a small, readable vocabulary.
"""

RELATIONSHIPS = {
    'IS_A': 'source is a kind of target',
    'PART_OF': 'source is a component or stage of target',
    'EXAMPLE_OF': 'source is a concrete instance of target',
    'USED_FOR': 'source serves the purpose target',
    'USES': 'source works by means of target',
    'REQUIRES': 'source needs target first, or cannot work without it',
    'ASSUMES': 'source holds only if target is true',
    'EXTENDS': 'source builds on or generalises target',
    'IMPLEMENTS': 'source puts target into practice',
    'CAUSES': 'source leads to target',
    'PREVENTS': 'source avoids or reduces target',
    'PRODUCES': 'source has target as its output',
    'MEASURES': 'source quantifies target',
    'ESTIMATES': 'source approximates target',
    'APPLIED_TO': 'source is used on target',
    'COMPARED_WITH': 'the text contrasts source and target',
    'ALTERNATIVE_TO': 'source can be chosen instead of target',
    'RELATED_TO': 'a clear link that none of the others fits',
}
