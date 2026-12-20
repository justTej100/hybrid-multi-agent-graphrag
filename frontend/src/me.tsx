import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { getMe, type MeResponse } from './api';

type MeState = { me: MeResponse | null; loaded: boolean };

const MeContext = createContext<MeState>({ me: null, loaded: false });

export function SignedIn({ me, children }: { me: MeResponse; children: ReactNode }) {
  const state = useMemo(() => ({ me, loaded: true }), [me]);
  return <MeContext.Provider value={state}>{children}</MeContext.Provider>;
}

export function MeProvider({ children }: { children: ReactNode }) {
  const known = useContext(MeContext);
  const [state, setState] = useState<MeState>(known);

  useEffect(() => {
    if (known.loaded) return;
    getMe()
      .then((me) => setState({ me, loaded: true }))
      .catch(() => setState({ me: null, loaded: true }));
  }, []);

  return <MeContext.Provider value={state}>{children}</MeContext.Provider>;
}

export function useMe(): MeResponse | null {
  return useContext(MeContext).me;
}

export function useMeLoaded(): boolean {
  return useContext(MeContext).loaded;
}
