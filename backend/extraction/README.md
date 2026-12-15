# Extraction

Reads equations, figures and tables from the pages that have them. Used by the ingestion worker only, never while answering.

## How a page is read

1. `detect.py` looks at every page with quick rules (maths fonts, pictures, drawings, captions). Other pages keep their ordinary text.
2. `client.py` sends a one-page PDF to `tool.py`, a separate process with its own Python environment. [MinerU](https://github.com/opendatalab/MinerU) finds the blocks on the page and writes formulas as LaTeX. Everything stays on that machine.
3. `latex.py` checks each formula: only commands KaTeX knows, brackets that match, and the same letters as the PDF has in that place.
4. `compose.py` puts the results back into the page. All other text comes from the PDF itself.
5. `reader.py` saves the text and the pictures, page by page.

What ends up in the text:

| Found | In the text | Picture |
|---|---|---|
| Equation that passes the checks | `\[ ... \]`, or `\( ... \)` in a sentence | No |
| Equation in doubt | `[equation, see page N]` | Yes |
| Sentence with a formula in doubt | The PDF's plain text | No |
| Table whose cells hold what is printed | A Markdown table | Yes |
| Other table with a caption | `[table, see page N]` | Yes |
| Figure | Its caption | Yes |

If the tool breaks on a page or takes longer than 150 seconds, the page keeps the text it has and carries on. After three failures in a row the tool is not used again in that run.

A page the tool failed on is left alone until the admin presses *Read again*. If there was no working tool at all, the page is *missed* and later runs read it. The scheduled run starts for missed pages at most three times ([the rule](../../docs/architecture/ingestion.md#when-the-reader-is-missing-or-fails)). The Admin page shows both counts (`extraction` in `GET /documents`).

## Files

| File | What it does |
|---|---|
| `detect.py` | Which pages need the slow reader |
| `tool.py` | The slow reader. Runs in its own environment and imports nothing from the app |
| `client.py` | Starts it without any of the app's keys, sends pages, stops it when it hangs |
| `latex.py`, `latex_commands.txt` | Checks formulas. The list holds the commands KaTeX 0.19.1 accepts |
| `compose.py` | Puts equations, tables and picture markers into the page's text |
| `reader.py` | The steps above for one page, and what happens when one fails |
| `images.py` | Stores the pictures in a private bucket of their own |
| `describe.py` | Optional AI descriptions of diagrams, off unless `FIGURE_LLM` is set |
| `relevant.py` | Which figures go with a piece of text, and who may see them |

## Trying it on your own computer

```
python -m venv reader
reader/bin/pip install mineru==4.4.6
MINERU_HOME=$PWD/reader-models reader/bin/mineru-kit models download --tier basic --small-backend onnx --source huggingface
```

Then set `EXTRACT_PYTHON` to that environment's Python and `MINERU_HOME` to the models folder. It needs about 2 GB of disk and 3 GB of memory. `requirements-extract.txt` has the pinned versions for Linux.
