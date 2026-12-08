/**
 * Choose which pages of a PDF to study before anything is uploaded or embedded.
 * The PDF is read here in the browser. Pages that look useless are preselected
 * with a reason, pages with printed solutions are marked as such, and everything can be changed.
 */
import { memo, useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { openPdf, type OpenPdf } from './pdfSource';
import type { PageChoice } from '../types';
import { formatRanges, parseRanges } from './ranges';
import { suggestSkips, suggestSolutions, type PageLines, type Suggestions } from './suggestions';

const THUMB_WIDTH = 116;
/** Pages drawn at the same time. More makes scrolling stutter. */
const DRAWING_AT_ONCE = 2;

/** Draws pages as they scroll into view, a few at a time, and forgets them when they are far away. */
class Thumbnails {
  private waiting: HTMLCanvasElement[] = [];
  private busy = 0;
  private readonly observer: IntersectionObserver;

  constructor(private readonly pdf: OpenPdf, root: HTMLElement) {
    this.observer = new IntersectionObserver(
      (entries) => {
        for (const { target, isIntersecting } of entries) {
          const canvas = target as HTMLCanvasElement;
          this.waiting = this.waiting.filter((item) => item !== canvas);
          if (isIntersecting) this.waiting.push(canvas);
          else canvas.width = canvas.height = 0; // free its memory
        }
        this.next();
      },
      { root, rootMargin: '400px 0px' },
    );
  }

  watch(canvas: HTMLCanvasElement) {
    this.observer.observe(canvas);
    return () => {
      this.observer.unobserve(canvas);
      this.waiting = this.waiting.filter((item) => item !== canvas);
    };
  }

  close() {
    this.observer.disconnect();
    this.waiting = [];
  }

  private next() {
    while (this.busy < DRAWING_AT_ONCE && this.waiting.length) {
      const canvas = this.waiting.shift()!;
      this.busy++;
      this.pdf
        .draw(Number(canvas.dataset.page), canvas, THUMB_WIDTH)
        .catch(() => undefined) // a page that cannot be drawn can still be chosen by its number
        .finally(() => {
          this.busy--;
          this.next();
        });
    }
  }
}

type PageState = 'include' | 'skip' | 'solutions';
type Sets = Record<'skip' | 'solutions', Set<number>>;
const LABELS: Record<PageState, string> = { include: 'included', skip: 'skipped', solutions: 'solutions' };

type CellProps = {
  page: number;
  state: PageState;
  reason?: string;
  focusable: boolean;
  thumbnails: Thumbnails | null;
  onToggle: (page: number) => void;
};

const PageCell = memo(function PageCell({ page, state, reason, focusable, thumbnails, onToggle }: CellProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  useEffect(() => (thumbnails && canvasRef.current ? thumbnails.watch(canvasRef.current) : undefined), [thumbnails]);
  return (
    <button
      type="button"
      className={`page-cell ${state}`}
      aria-label={`Page ${page}, ${LABELS[state]}${reason ? `. Looks like: ${reason}` : ''}`}
      tabIndex={focusable ? 0 : -1}
      data-cell={page}
      onClick={() => onToggle(page)}
    >
      <span className="page-cell-image">
        <canvas ref={canvasRef} data-page={page} aria-hidden="true" />
      </span>
      <span className="page-cell-label">
        <span>{page}</span>
        {state !== 'include' && <span className="page-cell-state">{state === 'skip' ? 'Skip' : 'Solutions'}</span>}
      </span>
      <span className="page-cell-reason">{reason ?? ''}</span>
    </button>
  );
});

type Props = {
  file: Blob;
  /** The choice made before, when changing a book that was uploaded already. */
  initial?: PageChoice;
  /** A solution manual: every page that is not skipped holds solutions. */
  manual?: boolean;
  confirmLabel: (kept: number) => string;
  busy: boolean;
  onConfirm: (pageCount: number, choice: PageChoice) => void;
  onCancel: () => void;
};

export default function PagePicker({ file, initial, manual = false, confirmLabel, busy, onConfirm, onCancel }: Props) {
  const [pdf, setPdf] = useState<OpenPdf | null>(null);
  const [error, setError] = useState('');
  const [read, setRead] = useState(0);
  const [suggestions, setSuggestions] = useState<Record<keyof Sets, Suggestions> | null>(null);
  const [chosen, setChosen] = useState<Sets>({ skip: new Set(initial?.skipped), solutions: new Set(manual ? [] : initial?.solutions) });
  /** What is being typed in a range box. The others show the current choice. */
  const [draft, setDraft] = useState<{ kind: keyof Sets; text: string } | null>(null);
  const [rangeError, setRangeError] = useState('');
  const [focused, setFocused] = useState(1);
  const [thumbnails, setThumbnails] = useState<Thumbnails | null>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  // Once the person has chosen something, late suggestions must not overwrite it.
  const touched = useRef(initial !== undefined);
  const id = useId();

  const choose = useCallback((sets: Sets) => {
    setChosen(sets);
    setDraft(null);
    setRangeError('');
  }, []);

  useEffect(() => {
    let cancelled = false;
    let opened: OpenPdf | null = null;
    (async () => {
      try {
        opened = await openPdf(file);
      } catch {
        if (!cancelled) setError('This PDF could not be read. It may be damaged or need a password.');
        return;
      }
      if (cancelled) return opened.close();
      setPdf(opened);
      const outline = await opened.outline().catch(() => []);
      const pages: PageLines[] = [];
      for (let page = 1; page <= opened.pageCount && !cancelled; page++) {
        pages.push(await opened.lines(page).catch(() => []));
        if (page % 10 === 0) {
          setRead(page);
          await new Promise((resolve) => setTimeout(resolve)); // let clicks and scrolling through
        }
      }
      if (cancelled) return;
      const skip = suggestSkips(pages, outline);
      const solutions: Suggestions = manual ? new Map() : suggestSolutions(pages, outline, skip);
      setSuggestions({ skip, solutions });
      if (!touched.current) choose({ skip: new Set(skip.keys()), solutions: new Set(solutions.keys()) });
    })();
    return () => {
      cancelled = true;
      opened?.close();
    };
  }, [file, manual, choose]);

  useEffect(() => {
    if (!pdf || !gridRef.current) return;
    const created = new Thumbnails(pdf, gridRef.current);
    setThumbnails(created);
    return () => created.close();
  }, [pdf]);

  const toggle = useCallback((page: number) => {
    touched.current = true;
    setFocused(page);
    setChosen((before) => {
      const next = { skip: new Set(before.skip), solutions: new Set(before.solutions) };
      // Include, skip, solutions, and around again.
      if (next.skip.delete(page)) {
        if (!manual) next.solutions.add(page);
      } else if (!next.solutions.delete(page)) next.skip.add(page);
      return next;
    });
    setDraft(null);
    setRangeError('');
  }, [manual]);

  const count = pdf?.pageCount ?? 0;

  const applyRanges = (): Sets | null => {
    if (draft === null) return chosen;
    const parsed = parseRanges(draft.text, count);
    if (parsed.error !== undefined) {
      setRangeError(parsed.error);
      return null;
    }
    const pages = new Set(parsed.pages);
    const other = draft.kind === 'skip' ? 'solutions' : 'skip';
    // A page has one use. The box that was changed last wins.
    const rest = new Set([...chosen[other]].filter((page) => !pages.has(page)));
    const next = draft.kind === 'skip' ? { skip: pages, solutions: rest } : { skip: rest, solutions: pages };
    touched.current = true;
    choose(next);
    return next;
  };

  const onGridKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const cells = [...(gridRef.current?.querySelectorAll<HTMLElement>('.page-cell') ?? [])];
    const columns = Math.max(1, cells.findIndex((cell) => cell.offsetTop !== cells[0].offsetTop));
    const moves: Record<string, number> = {
      ArrowRight: focused + 1,
      ArrowLeft: focused - 1,
      ArrowDown: focused + columns,
      ArrowUp: focused - columns,
      Home: 1,
      End: count,
    };
    const target = moves[event.key];
    if (target === undefined) return;
    event.preventDefault();
    if (target < 1 || target > count) return;
    setFocused(target);
    cells[target - 1]?.focus();
  };

  const pages = useMemo(() => Array.from({ length: count }, (_, index) => index + 1), [count]);
  const left = chosen.skip.size + chosen.solutions.size;
  const allSkipped = count > 0 && left >= count;
  const suggested = suggestions ? suggestions.skip.size + suggestions.solutions.size : 0;
  const summary = [
    `Skipping ${chosen.skip.size} of ${count} pages`,
    ...(chosen.solutions.size ? [`${chosen.solutions.size} with solutions`] : []),
  ].join(', ');

  const ranges = (kind: keyof Sets, label: string, placeholder: string) => (
    <label className="page-picker-ranges">
      <span>{label}</span>
      <input
        className="upload-input"
        value={draft?.kind === kind ? draft.text : formatRanges(chosen[kind])}
        placeholder={placeholder}
        disabled={!pdf || busy}
        aria-invalid={Boolean(rangeError) && draft?.kind === kind}
        aria-describedby={`${id}-error`}
        onChange={(event) => setDraft({ kind, text: event.target.value })}
        onBlur={applyRanges}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault();
            applyRanges();
          }
        }}
      />
    </label>
  );

  if (error) {
    return (
      <div className="page-picker">
        <p className="login-error" role="alert">{error}</p>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Choose another PDF</button>
      </div>
    );
  }

  return (
    <section className="page-picker" aria-labelledby={`${id}-title`}>
      <h3 className="page-picker-title" id={`${id}-title`}>Choose pages</h3>
      <p className="page-sub">
        Skipped pages are never sent to the AI services. The PDF itself is kept whole. Numbers count from the first page of the PDF,
        so they may differ from the numbers printed in the book.{' '}
        {manual
          ? 'All other pages are read for solutions and never searched.'
          : 'Pages with solutions are matched to the exercises. They stay out of the search, so the tutor cannot quote them. Press a page to go from included to skipped to solutions.'}
      </p>
      <div className="page-picker-controls">
        {ranges('skip', 'Pages to skip', '1-12, 498-512')}
        {!manual && ranges('solutions', 'Pages with solutions', '480-497')}
        <button
          type="button"
          className="btn btn-ghost"
          disabled={!suggestions || busy}
          onClick={() => {
            touched.current = true;
            choose({ skip: new Set(suggestions?.skip.keys()), solutions: new Set(suggestions?.solutions.keys()) });
          }}
        >
          Use suggestions{suggestions ? ` (${suggested})` : ''}
        </button>
        <button
          type="button"
          className="btn btn-ghost"
          disabled={!pdf || busy}
          onClick={() => {
            touched.current = true;
            choose({ skip: new Set(), solutions: new Set() });
          }}
        >
          Include all
        </button>
      </div>
      <p className="login-error page-picker-error" id={`${id}-error`} role="alert">
        {rangeError || (allSkipped ? 'Keep at least one page to study from.' : '')}
      </p>
      <p className="page-picker-count" role="status">
        {!pdf
          ? 'Opening the PDF…'
          : suggestions
            ? summary
            : `${summary}. Looking for pages to skip: ${read} read…`}
      </p>
      <div className="page-grid" ref={gridRef} role="group" aria-label="Pages. Press one to change what it is for." onKeyDown={onGridKey}>
        {pages.map((page) => (
          <PageCell
            key={page}
            page={page}
            state={chosen.skip.has(page) ? 'skip' : chosen.solutions.has(page) ? 'solutions' : 'include'}
            reason={suggestions?.skip.get(page) ?? suggestions?.solutions.get(page)}
            focusable={page === focused}
            thumbnails={thumbnails}
            onToggle={toggle}
          />
        ))}
      </div>
      <div className="page-picker-actions">
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={onCancel}>Cancel</button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!pdf || busy || allSkipped}
          onClick={() => {
            const final = applyRanges();
            if (!final || final.skip.size + final.solutions.size >= count) return;
            const sorted = (pages: Set<number>) => [...pages].sort((a, b) => a - b);
            onConfirm(count, { skipped: sorted(final.skip), solutions: sorted(final.solutions) });
          }}
        >
          {busy ? 'Working…' : confirmLabel(count - left)}
        </button>
      </div>
    </section>
  );
}
