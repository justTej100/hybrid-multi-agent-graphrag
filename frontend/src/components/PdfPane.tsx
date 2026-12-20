import { Suspense, type ComponentProps } from 'react';
import { lazyPart } from '../lazyPart';

const PdfViewer = lazyPart(() => import('./PdfViewer'));

export const loadPdfViewer = PdfViewer.load;

export default function PdfPane(props: ComponentProps<typeof PdfViewer>) {
  return (
    <Suspense fallback={<p className="loading">Opening the PDF…</p>}>
      <PdfViewer {...props} />
    </Suspense>
  );
}
