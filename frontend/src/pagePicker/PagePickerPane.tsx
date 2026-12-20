import { Suspense, type ComponentProps } from 'react';
import { lazyPart } from '../lazyPart';

const PagePicker = lazyPart(() => import('./PagePicker'));

export default function PagePickerPane(props: ComponentProps<typeof PagePicker>) {
  return (
    <Suspense fallback={<p className="loading">Opening the PDF…</p>}>
      <PagePicker {...props} />
    </Suspense>
  );
}
