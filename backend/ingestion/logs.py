from __future__ import annotations

import logging
import sys
import threading
import warnings

from ingestion.errors import describe


class _Plain(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return f'{self.formatTime(record, "%H:%M:%S")} {record.getMessage()}'


def public_logging(stream=None) -> None:
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(_Plain())
    handler.addFilter(lambda record: record.name.split('.')[0] in ('ingestion', 'llm_fallback'))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    warnings.simplefilter('ignore')

    def hook(kind, value, _traceback) -> None:
        print(f'Stopped by an unexpected error: {describe(value)}', file=sys.stderr)

    sys.excepthook = hook
    threading.excepthook = lambda args: hook(args.exc_type, args.exc_value, None)
