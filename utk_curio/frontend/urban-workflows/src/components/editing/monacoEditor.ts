/**
 * Monaco's editor, ready to mount: what `Editor` loads on demand. The setup
 * comes first, since an editor mounted without it downloads Monaco from a CDN.
 * So nothing else may import this component from `@monaco-editor/react`.
 */
import "./monacoSetup";

export { default } from "@monaco-editor/react";
