/**
 * Choose which pages of a PDF to study before anything is uploaded or embedded.
 * The PDF is read here in the browser. Pages that look useless are preselected
 * with a reason, and everything can be changed.
 */
import { memo, useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { openPdf, type OpenPdf } from './pdfSource';
import { formatRanges, parseRanges } from './ranges';
import { suggestSkips, type PageLines, type Suggestions } from './suggestions';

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

type CellProps = {
  page: number;
  skipped: boolean;
  reason?: string;
  focusable: boolean;
  thumbnails: Thumbnails | null;
  onToggle: (page: number) => void;
};

const PageCell = memo(function PageCell({ page, skipped, reason, focusable, thumbnails, onToggle }: CellProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  useEffect(() => (thumbnails && canvasRef.current ? thumbnails.watch(canvasRef.current) : undefined), [thumbnails]);
  return (
    <button
      type="button"
      className={skipped ? 'page-cell skipped' : 'page-cell'}
      aria-pressed={skipped}
      aria-label={`Skip page ${page}${reason ? `, ${reason}` : ''}`}
      tabIndex={focusable ? 0 : -1}
      data-cell={page}
      onClick={() => onToggle(page)}
    >
      <span className="page-cell-image">
        <canvas ref={canvasRef} data-page={page} aria-hidden="true" />
      </span>
      <span className="page-cell-label">
        <span>{page}</span>
        {skipped && <span className="page-cell-state">Skip</span>}
      </span>
      <span className="page-cell-reason">{reason ?? ''}</span>
    </button>
  );
});

type Props = {
  file: Blob;
  /** Pages already left out, when changing a book that was uploaded before. */
  initialSkipped?: number[];
  confirmLabel: (kept: number) => string;
  busy: boolean;
  onConfirm: (pageCount: number, skipped: number[]) => void;
  onCancel: () => void;
};

export default function PagePicker({ file, initialSkipped, confirmLabel, busy, onConfirm, onCancel }: Props) {
  const [pdf, setPdf] = useState<OpenPdf | null>(null);
  const [error, setError] = useState('');
  const [read, setRead] = useState(0);
  const [suggestions, setSuggestions] = useState<Suggestions | null>(null);
  const [skipped, setSkipped] = useState<Set<number>>(new Set(initialSkipped));
  /** What is being typed in the range box. Null shows the current choice. */
  const [draft, setDraft] = useState<string | null>(null);
  const [rangeError, setRangeError] = useState('');
  const [focused, setFocused] = useState(1);
  const [thumbnails, setThumbnails] = useState<Thumbnails | null>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  // Once the person has chosen something, late suggestions must not overwrite it.
  const touched = useRef(initialSkipped !== undefined);
  const id = useId();

  const choose = useCallback((pages: Set<number>) => {
    setSkipped(pages);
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
      const found = suggestSkips(pages, outline);
      setSuggestions(found);
      if (!touched.current) choose(new Set(found.keys()));
    })();
    return () => {
      cancelled = true;
      opened?.close();
    };
  }, [file, choose]);

  useEffect(() => {
    if (!pdf || !gridRef.current) return;
    const created = new Thumbnails(pdf, gridRef.current);
    setThumbnails(created);
    return () => created.close();
  }, [pdf]);

  const toggle = useCallback((page: number) => {
    touched.current = true;
    setFocused(page);
    setSkipped((before) => {
      const next = new Set(before);
      if (!next.delete(page)) next.add(page);
      return next;
    });
    setDraft(null);
    setRangeError('');
  }, []);

  const count = pdf?.pageCount ?? 0;

  const applyRanges = (): Set<number> | null => {
    if (draft === null) return skipped;
    const parsed = parseRanges(draft, count);
    if (parsed.error !== undefined) {
      setRangeError(parsed.error);
      return null;
    }
    const pages = new Set(parsed.pages);
    touched.current = true;
    choose(pages);
    return pages;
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
  const allSkipped = count > 0 && skipped.size >= count;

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
        so they may differ from the numbers printed in the book.
      </p>
      <div className="page-picker-controls">
        <label className="page-picker-ranges">
          <span>Pages to skip</span>
          <input
            className="upload-input"
            value={draft ?? formatRanges(skipped)}
            placeholder="1-12, 498-512"
            disabled={!pdf || busy}
            aria-invalid={Boolean(rangeError)}
            aria-describedby={`${id}-error`}
            onChange={(event) => setDraft(event.target.value)}
            onBlur={applyRanges}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault();
                applyRanges();
              }
            }}
          />
        </label>
        <button
          type="button"
          className="btn btn-ghost"
          disabled={!suggestions || busy}
          onClick={() => {
            touched.current = true;
            choose(new Set(suggestions?.keys()));
          }}
        >
          Use suggestions{suggestions ? ` (${suggestions.size})` : ''}
        </button>
        <button
          type="button"
          className="btn btn-ghost"
          disabled={!pdf || busy}
          onClick={() => {
            touched.current = true;
            choose(new Set());
          }}
        >
          Include all
        </button>
      </div>
      <p className="login-error page-picker-error" id={`${id}-error`} role="alert">
        {rangeError || (allSkipped ? 'Keep at least one page.' : '')}
      </p>
      <p className="page-picker-count" role="status">
        {!pdf
          ? 'Opening the PDF…'
          : suggestions
            ? `Skipping ${skipped.size} of ${count} pages`
            : `Skipping ${skipped.size} of ${count} pages. Looking for pages to skip: ${read} read…`}
      </p>
      <div className="page-grid" ref={gridRef} role="group" aria-label="Pages. Press one to skip or include it." onKeyDown={onGridKey}>
        {pages.map((page) => (
          <PageCell
            key={page}
            page={page}
            skipped={skipped.has(page)}
            reason={suggestions?.get(page)}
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
            const chosen = applyRanges();
            if (chosen && chosen.size < count) onConfirm(count, [...chosen].sort((a, b) => a - b));
          }}
        >
          {busy ? 'Working…' : confirmLabel(count - skipped.size)}
        </button>
      </div>
    </section>
  );
}
