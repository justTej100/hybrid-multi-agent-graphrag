import { Fragment, useMemo } from 'react';
import FormulaView from './FormulaView';
import { splitMath } from './splitMath';

export default function MathText({ text, inline }: { text: string; inline?: boolean }) {
  const segments = useMemo(() => splitMath(text), [text]);
  return segments.map((segment, index) =>
    typeof segment === 'string' ? (
      <Fragment key={index}>{segment}</Fragment>
    ) : (
      <FormulaView key={index} formula={segment} inline={inline} />
    ),
  );
}
