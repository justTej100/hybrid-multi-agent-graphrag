import { pdfjs } from 'react-pdf';

const address = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString();

export function startPdfWorker() {
  pdfjs.GlobalWorkerOptions.workerSrc = address;
}
