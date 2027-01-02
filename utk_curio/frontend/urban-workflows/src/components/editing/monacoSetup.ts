/**
 * Monaco, set up for every code editor of the page: the workers of its
 * languages, Monaco itself handed to the wrapper that would otherwise download
 * it from a CDN, a document's suggestions with what each means, and the code
 * font measured again once it lands.
 *
 * Loaded on demand with `monacoEditor`. Jest has neither workers nor
 * `import.meta`, so setupTests.ts leaves this module out there.
 */
import * as monaco from "monaco-editor";
import { loader } from "@monaco-editor/react";
import { remeasureWhenTheCodeFontLoads } from "../../styles/fontTokens";
import { withMeanings } from "./documentRules";

(self as any).MonacoEnvironment = {
  getWorker(_: string, label: string) {
    if (label === "json") {
      return new Worker(
        new URL("monaco-editor/esm/vs/language/json/json.worker", import.meta.url)
      );
    }
    if (label === "css" || label === "scss" || label === "less") {
      return new Worker(
        new URL("monaco-editor/esm/vs/language/css/css.worker", import.meta.url)
      );
    }
    if (label === "html" || label === "handlebars" || label === "razor") {
      return new Worker(
        new URL("monaco-editor/esm/vs/language/html/html.worker", import.meta.url)
      );
    }
    if (label === "typescript" || label === "javascript") {
      return new Worker(
        new URL("monaco-editor/esm/vs/language/typescript/ts.worker", import.meta.url)
      );
    }
    return new Worker(
      new URL("monaco-editor/esm/vs/editor/editor.worker", import.meta.url)
    );
  },
};

// Monaco registers its own suggestions in JSON once an editor first holds some.
const { registerCompletionItemProvider } = monaco.languages;
Object.assign(monaco.languages, {
  registerCompletionItemProvider: ((selector, provider) =>
    registerCompletionItemProvider(
      selector,
      selector === "json" ? withMeanings(provider) : provider,
    )) as typeof registerCompletionItemProvider,
});

loader.config({ monaco });
(window as unknown as { monaco: typeof monaco }).monaco = monaco;
// An editor started before the code font loaded measures it once it lands.
remeasureWhenTheCodeFontLoads(() => monaco.editor.remeasureFonts());
