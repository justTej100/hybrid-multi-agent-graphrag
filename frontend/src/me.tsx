import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { getMe, type MeResponse } from './api';

type MeState = { me: MeResponse | null; loaded: boolean };

const MeContext = createContext<MeState>({ me: null, loaded: false });

/** Who is signed in. `me` stays null for visitors who have not signed in. */
export function MeProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<MeState>({ me: null, loaded: false });

  useEffect(() => {
    getMe()
      .then((me) => setState({ me, loaded: true }))
      .catch(() => setState({ me: null, loaded: true }));
  }, []);

  return <MeContext.Provider value={state}>{children}</MeContext.Provider>;
}

export function useMe(): MeResponse | null {
  return useContext(MeContext).me;
}

/** False until we know whether the visitor is signed in. */
export function useMeLoaded(): boolean {
  return useContext(MeContext).loaded;
}
