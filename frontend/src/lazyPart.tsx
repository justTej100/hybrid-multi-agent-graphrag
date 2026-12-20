import { lazy, type ComponentType } from 'react';

function CouldNotLoad() {
  return (
    <div role="alert">
      <p>This part of OpenBook could not be loaded. Check your connection, then reload the page.</p>
      <button type="button" className="btn" onClick={() => window.location.reload()}>
        Reload
      </button>
    </div>
  );
}

type Loaded<Props> = { default: ComponentType<Props> };

export function lazyPart<Props>(fetchPart: () => Promise<Loaded<Props>>) {
  let loading: Promise<Loaded<Props>> | null = null;
  const load = () =>
    (loading ??= fetchPart().catch(() => {
      loading = null;
      return { default: CouldNotLoad };
    }));
  return Object.assign(lazy(load), { load });
}
