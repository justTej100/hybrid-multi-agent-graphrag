// The packages (react, vite, jsdom) are installed in frontend/, so the tests here look for them there.
import { registerHooks } from 'node:module';

const HERE = new URL('./', import.meta.url).href;
const FRONTEND = new URL('../../frontend/package.json', import.meta.url).href;

registerHooks({
  resolve(name, context, next) {
    const isPackage = !/^(\.|\/|node:|file:|data:)/.test(name);
    return next(name, isPackage && context.parentURL?.startsWith(HERE) ? { ...context, parentURL: FRONTEND } : context);
  },
});
