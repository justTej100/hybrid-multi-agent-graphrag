/** Reads a PDF in the browser for the page chooser: text, outline and small pictures of pages. */
import { pdfjs } from 'react-pdf';
import '../pdfWorker';
import type { OutlineEntry, PageLines } from './suggestions';

export type OpenPdf = {
  pageCount: number;
  outline: () => Promise<OutlineEntry[]>;
  lines: (page: number) => Promise<PageLines>;
  /** Draws the page into the canvas, `width` CSS pixels wide. */
  draw: (page: number, canvas: HTMLCanvasElement, width: number) => Promise<void>;
  close: () => void;
};

type Outline = Awaited<ReturnType<Awaited<ReturnType<typeof pdfjs.getDocument>['promise']>['getOutline']>>;

export async function openPdf(file: Blob): Promise<OpenPdf> {
  const task = pdfjs.getDocument({ data: await file.arrayBuffer() });
  const pdf = await task.promise;

  async function pageOf(dest: unknown): Promise<number | null> {
    try {
      const target = typeof dest === 'string' ? await pdf.getDestination(dest) : dest;
      if (!Array.isArray(target) || !target.length) return null;
      return typeof target[0] === 'number' ? target[0] + 1 : (await pdf.getPageIndex(target[0])) + 1;
    } catch {
      return null; // a broken bookmark
    }
  }

  async function flatten(items: Outline, level: number, out: OutlineEntry[]) {
    for (const item of items ?? []) {
      const page = await pageOf(item.dest);
      if (page) out.push({ title: item.title, page, level });
      await flatten(item.items, level + 1, out);
    }
  }

  return {
    pageCount: pdf.numPages,
    async outline() {
      const out: OutlineEntry[] = [];
      await flatten(await pdf.getOutline(), 0, out);
      return out;
    },
    async lines(number) {
      const page = await pdf.getPage(number);
      const content = await page.getTextContent();
      const lines = [''];
      for (const item of content.items) {
        if (!('str' in item)) continue;
        lines[lines.length - 1] += item.str;
        if (item.hasEOL) lines.push('');
      }
      page.cleanup();
      return lines;
    },
    async draw(number, canvas, width) {
      const page = await pdf.getPage(number);
      const viewport = page.getViewport({ scale: width / page.getViewport({ scale: 1 }).width });
      canvas.width = Math.round(viewport.width);
      canvas.height = Math.round(viewport.height);
      const canvasContext = canvas.getContext('2d');
      if (canvasContext) await page.render({ canvasContext, viewport }).promise;
      page.cleanup();
    },
    close() {
      void task.destroy();
    },
  };
}
