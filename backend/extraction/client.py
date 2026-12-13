from __future__ import annotations

"""Talks to the slow reader (tool.py), which runs as a separate process.

Separate because it is large, needs packages this app should not depend on, and may
crash or hang on a strange page. Then only its process ends, and the page keeps its plain text.
"""

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

TOOL = Path(__file__).parent / 'tool.py'
START_SECONDS = 180
PAGE_SECONDS = 150
# Everything the tool gets to see of the environment. Never the keys of this app.
_PASSED_ON = (
    'PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR', 'TEMP', 'TMP', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'USERPROFILE', 'APPDATA',
    'LOCALAPPDATA', 'PROGRAMDATA', 'NUMBER_OF_PROCESSORS', 'MINERU_HOME', 'HF_HOME', 'OMP_NUM_THREADS',
)  # fmt: skip


class ReaderFailed(RuntimeError):
    """The page could not be read slowly. Says why without quoting the page."""


def tool_python() -> str | None:
    """The Python that has the reader installed (EXTRACT_PYTHON), or None when there is none here."""
    path = os.environ.get('EXTRACT_PYTHON', '').strip()
    return path if path and Path(path).is_file() else None


class ReaderMissing(ReaderFailed):
    """There is no working reader here, whatever the page."""


class Tool:
    def __init__(self, python: str, page_seconds: float = PAGE_SECONDS, start_seconds: float = START_SECONDS, script: Path = TOOL):
        self._command = [python, '-I', str(script)]
        self._page_seconds, self._start_seconds = page_seconds, start_seconds
        self._process: subprocess.Popen | None = None
        self._answers: queue.Queue[str | None] = queue.Queue()

    def _start(self) -> None:
        env = {key: os.environ[key] for key in _PASSED_ON if key in os.environ}
        env.update(
            MINERU_TELEMETRY_DISABLED='1', HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', MINERU_DEVICE_MODE='cpu', PYTHONUTF8='1'
        )
        self._answers = queue.Queue()
        try:
            self._process = subprocess.Popen(
                self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True, encoding='utf-8'
            )
            threading.Thread(target=self._listen, args=(self._process, self._answers), daemon=True).start()
            ready = self._answer(self._start_seconds).get('ready')
        except (OSError, ReaderFailed):
            ready = False
        if not ready:
            self.close()
            raise ReaderMissing('the reader did not start')

    @staticmethod
    def _listen(process: subprocess.Popen, answers: queue.Queue) -> None:
        for line in process.stdout:
            answers.put(line)
        answers.put(None)

    def _answer(self, seconds: float) -> dict:
        try:
            line = self._answers.get(timeout=seconds)
        except queue.Empty:
            self.close()
            raise ReaderFailed('the reader took too long') from None
        if line is None:
            self.close()
            raise ReaderFailed('the reader stopped')
        try:
            answer = json.loads(line)
        except ValueError:
            self.close()
            raise ReaderFailed('the reader gave no usable answer') from None
        return answer

    def read(self, pdf: Path, folder: Path) -> list[dict]:
        """The blocks of a one-page PDF. Their pictures are saved in `folder`."""
        if self._process is None or self._process.poll() is not None:
            self._start()
        try:
            self._process.stdin.write(json.dumps({'pdf': str(pdf), 'out': str(folder)}) + '\n')
            self._process.stdin.flush()
        except OSError:
            self.close()
            raise ReaderFailed('the reader stopped') from None
        answer = self._answer(self._page_seconds)
        if 'blocks' not in answer:
            raise ReaderFailed(f"the reader failed ({answer.get('error', 'unknown')})")
        return answer['blocks']

    def close(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        if process.poll() is None:
            if sys.platform == 'win32':  # its rendering helper is a child of its own
                subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], capture_output=True, check=False)
            process.kill()
        process.wait(timeout=30)
        for pipe in (process.stdin, process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
