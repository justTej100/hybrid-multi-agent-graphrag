/**
 * Builds the UI demo into one self-contained file, docs/ui/index.html, that
 * opens from disk with no server: `npm run build:demo`.
 * The app is unchanged; only the entry (src/demo/main.tsx) and the code that reads PDFs differ.
 */
import path from 'node:path';
import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

const demoDir = path.resolve(__dirname, 'src/demo');

/** The sample books are not real PDFs, so the two modules that read PDFs are swapped for stand-ins. */
const STAND_INS: [RegExp, string][] = [
  [/(^|\/)PdfViewer$/, 'DemoPdfViewer.tsx'],
  [/(^|\/)pdfSource$/, 'demoPdfSource.ts'],
];

function demoPdfs(): Plugin {
  return {
    name: 'demo-pdfs',
    enforce: 'pre',
    resolveId(source, importer) {
      if (!importer || path.normalize(importer).startsWith(demoDir)) return null;
      const standIn = STAND_INS.find(([name]) => name.test(source));
      return standIn ? path.join(demoDir, standIn[1]) : null;
    },
  };
}

/** Put the script and styles inside the HTML: browsers will not load module files from file:// URLs. */
function singleFile(): Plugin {
  return {
    name: 'demo-single-file',
    enforce: 'post',
    generateBundle(_options, bundle) {
      const page = bundle['demo.html'];
      if (!page || page.type !== 'asset') return;
      let html = String(page.source).replace(/\r/g, ''); // same output when Git checked the page out with CRLF
      for (const [name, chunk] of Object.entries(bundle)) {
        if (chunk.type === 'chunk' && chunk.isEntry) {
          const code = chunk.code.replace(/<\/script/gi, '<\\/script');
          html = html.replace(new RegExp(`<script[^>]*src="[^"]*${chunk.fileName}"[^>]*></script>`), () => '');
          html = html.replace('</body>', () => `<script type="module">${code}</script>\n</body>`);
          delete bundle[name];
        } else if (chunk.type === 'asset' && chunk.fileName.endsWith('.css')) {
          html = html.replace(new RegExp(`<link[^>]*href="[^"]*${chunk.fileName}"[^>]*>`), () => `<style>${chunk.source}</style>`);
          delete bundle[name];
        }
      }
      delete bundle['demo.html'];
      this.emitFile({ type: 'asset', fileName: 'index.html', source: html });
    },
  };
}

export default defineConfig({
  plugins: [demoPdfs(), react(), singleFile()],
  base: './',
  build: {
    outDir: '../docs/ui',
    emptyOutDir: false,
    assetsInlineLimit: 100_000_000,
    cssCodeSplit: false,
    modulePreload: false,
    rollupOptions: {
      input: path.resolve(__dirname, 'demo.html'),
      output: { inlineDynamicImports: true },
    },
  },
});
