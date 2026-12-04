/** Where pdf.js finds its worker. It must match react-pdf's pdfjs-dist version (see package.json). */
import { pdfjs } from 'react-pdf';

pdfjs.GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString();
