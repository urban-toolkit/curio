/**
 * What Monaco checks the page's JSON editors by, and what it suggests in them.
 *
 * A node that holds a document of its package's grammar gives its editor the
 * grammar's rules, a JSON Schema (`DocumentRun` in registry/types). The editor
 * suggests the names and the choices the rules give, each with what it means
 * beside it, and underlines in red what they do not take. Any other JSON
 * editor, a chart's or a map's, is checked as JSON alone.
 *
 * Monaco has one setting for all the JSON editors of a page, so this module
 * alone writes it, with the rules of every document open, each for the path of
 * its editor's model.
 */
import { useEffect } from "react";
import type { editor, languages, Position } from "monaco-editor";
import type { DocumentRun } from "../../registry/types";
import type { Rules } from "../../utils/references/documentWords";

/** The draft of JSON Schema the rules are in, by which a run checks them too
 * (`sandbox/util/documents.py`). */
const DRAFT = "https://json-schema.org/draft/2020-12/schema";

/** A document's names and choices stand in quotes, where Monaco suggests
 * nothing until it is asked, and its rules alone say what goes there. */
export const DOCUMENT_SUGGESTIONS = {
    quickSuggestions: { other: true, comments: false, strings: true },
    wordBasedSuggestions: "off",
} as const;

/** The rules of each document open on the page, by the path of its model. */
const opened = new Map<string, Rules>();

/** The path of the model of node *nodeId*'s document, which Monaco also reads
 * as a pattern: any letter of the id that means something there is a number. */
export const documentPath = (nodeId: string): string =>
    `document-${nodeId.replace(/[^\w-]/g, (letter) => `.${letter.charCodeAt(0)}.`)}.json`;

/** Has *monaco* check every JSON editor of the page: a document by its rules,
 * any other as JSON. */
export function checkJson(monaco: any): void {
    // Typed as deprecated in Monaco's core, and there once its JSON part is.
    monaco?.languages?.json?.jsonDefaults?.setDiagnosticsOptions?.({
        validate: true,
        // A Vega-Lite spec names a schema of 2 MB in its `$schema`. Monaco
        // would fetch it and check by it as the editor first shows, and hold
        // the page while it does.
        enableSchemaRequest: false,
        // And would mark each spec for the schema it did not fetch (#494).
        schemaRequest: "ignore",
        schemaValidation: "error",
        schemas: [...opened].map(([path, rules]) => ({
            uri: `curio://grammars/${path}`,
            fileMatch: [path],
            schema: { ...rules, $schema: DRAFT },
        })),
    });
}

/** Has *monaco* check the document at *path*, which *documentRun* takes, by its
 * grammar's rules while its editor is open. Nothing for a node that holds none. */
export function useDocumentRules(monaco: any, path: string | undefined, documentRun: DocumentRun | null | undefined): void {
    const rules = documentRun?.rules;
    useEffect(() => {
        if (!monaco || !path) return undefined;
        if (rules) opened.set(path, rules);
        checkJson(monaco);
        return () => {
            if (opened.delete(path)) checkJson(monaco);
        };
    }, [monaco, path, rules]);
}

/** *range*, what a pick takes the place of, up to the caret when the text there
 * has no closing quote yet: Monaco reads such a text to the end of its line,
 * and the pick would take the brackets after it too. */
function upToTheCaret(
    model: editor.ITextModel, caret: Position, range: languages.CompletionItem["range"],
): languages.CompletionItem["range"] {
    if (!range || !("endColumn" in range) || range.endLineNumber !== caret.lineNumber) return range;
    const text = model.getValueInRange(range);
    return text.startsWith('"') && !/[^\\]"$/.test(text) ? { ...range, endColumn: caret.column } : range;
}

/**
 * *provider*, Monaco's suggestions in JSON, as this page has them: in a
 * document, each name and choice with what it means beside it, where Monaco
 * keeps that for a panel of its own, and in the order the rules give them,
 * where Monaco sorts them by letter. A pick takes the place of what was typed,
 * and of nothing after it.
 */
export function withMeanings(provider: languages.CompletionItemProvider): languages.CompletionItemProvider {
    return {
        triggerCharacters: provider.triggerCharacters,
        async provideCompletionItems(model, position, context, token) {
            const found = await provider.provideCompletionItems(model, position, context, token);
            if (!found || !opened.has(model.uri.path.slice(1))) return found;
            const meanings = found.suggestions.map(({ documentation }) => (typeof documentation === "string" ? documentation : ""));
            // What each of several says alike is what the value is for, and no choice's own meaning.
            const alike = meanings.length > 1 && new Set(meanings).size === 1;
            return {
                ...found,
                suggestions: found.suggestions.map((suggestion, at) => ({
                    ...suggestion,
                    label: {
                        label: typeof suggestion.label === "string" ? suggestion.label : suggestion.label.label,
                        description: alike ? "" : meanings[at],
                    },
                    sortText: String(at).padStart(5, "0"),
                    range: upToTheCaret(model, position, suggestion.range),
                })),
            };
        },
    };
}
