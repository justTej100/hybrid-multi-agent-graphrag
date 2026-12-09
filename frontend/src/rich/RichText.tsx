import { useMemo } from 'react';
import ReactMarkdown, { type Components, type Options } from 'react-markdown';
import FormulaView from './FormulaView';
import { hideMath, mathAndTables } from './markdownPlugins';

/** Markdown with maths and pipe tables. Raw HTML in the text is shown as text. */
export default function RichText({ text }: { text: string }) {
  const { markdown, plugins, components } = useMemo(() => {
    const { markdown, formulas } = hideMath(text);
    const components: Components = {
      span({ node, children, ...props }) {
        const formula = formulas[Number(node?.properties.dataFormula)];
        return formula ? <FormulaView formula={formula} /> : <span {...props}>{children}</span>;
      },
      table: ({ children }) => (
        <div className="table-scroll">
          <table>{children}</table>
        </div>
      ),
    };
    return { markdown, components, plugins: [[mathAndTables, { formulas }]] as Options['remarkPlugins'] };
  }, [text]);

  return (
    <ReactMarkdown remarkPlugins={plugins} components={components}>
      {markdown}
    </ReactMarkdown>
  );
}
