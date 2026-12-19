import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { Formula } from './splitMath';

type Renderer = typeof import('./katexRender');
let renderer: Renderer | null = null;
let loading: Promise<Renderer | null> | null = null;

export function loadKatex(): Promise<Renderer | null> {
  loading ??= import('./katexRender').then(
    (module) => (renderer = module),
    () => (loading = null),
  );
  return loading;
}

type Props = { formula: Formula; inline?: boolean };

export default function FormulaView({ formula, inline = false }: Props) {
  const [katex, setKatex] = useState(renderer);
  const box = useRef<HTMLSpanElement>(null);
  const display = formula.display && !inline;

  useEffect(() => {
    if (katex) return;
    let live = true;
    void loadKatex().then((module) => live && setKatex(module));
    return () => {
      live = false;
    };
  }, [katex]);

  const html = useMemo(() => katex?.renderTex(formula.tex, display) ?? null, [katex, formula.tex, display]);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el || display) return;
    el.classList.remove('math-wide');
    const room = el.parentElement?.clientWidth ?? 0;
    const parts = [...el.querySelectorAll<HTMLElement>('.katex-html > .base')];
    if (room && parts.some((part) => part.offsetWidth > room)) el.classList.add('math-wide');
  }, [html, display]);

  if (html === null) return <span className="math-source">{formula.source}</span>;
  return <span ref={box} className={display ? 'math-display' : 'math-inline'} dangerouslySetInnerHTML={{ __html: html }} />;
}
