/**
 * A node's code or spec editor: Monaco's, in a file of its own that a page
 * loads once it shows an editor. The gallery asks for that file ahead, once it
 * is idle, the canvas as it opens (`loadEditor`, src/index.tsx), and a
 * dashboard when a tile shows its code.
 */
import React, { Suspense, useState } from "react";
import type { EditorProps } from "@monaco-editor/react";
import ErrorBoundary from "../ErrorBoundary";

type EditorFile = typeof import("./monacoEditor");

/** How long after a lost download the next one starts: doubled each time, up to the longest. */
const FIRST_RETRY_MS = 1_000;
const LONGEST_RETRY_MS = 30_000;

let loaded: EditorFile | null = null;
let loading: Promise<EditorFile> | null = null;

async function askUntilItComes(): Promise<EditorFile> {
    for (let wait = FIRST_RETRY_MS; ; wait = Math.min(2 * wait, LONGEST_RETRY_MS)) {
        try {
            loaded = await import(/* webpackChunkName: "monaco" */ "./monacoEditor");
            return loaded;
        } catch (error) {
            console.error(`[Editor] the code editor did not load; trying again in ${wait / 1000} s:`, error);
            await new Promise((resolve) => setTimeout(resolve, wait));
        }
    }
}

/**
 * The editor's file, asked for once however many editors wait for it. It never
 * rejects, since `React.lazy` would keep a failure for as long as the page is
 * open: a download that is lost is followed by another, until the file comes.
 */
export function loadEditor(): Promise<EditorFile> {
    loading ??= askUntilItComes();
    return loading;
}

const EditorOnceLoaded = React.lazy(loadEditor);

/** What Monaco's own wrapper shows until its editor is there, so nothing moves when the file comes. */
function EditorLoading() {
    return (
        // A capture waits for the page to show none of these.
        <section
            data-curio-editor="loading"
            style={{ display: "flex", position: "relative", textAlign: "initial", width: "100%", height: "100%" }}
        >
            <div style={{ display: "flex", height: "100%", width: "100%", justifyContent: "center", alignItems: "center" }}>
                Loading...
            </div>
        </section>
    );
}

export default function Editor(props: EditorProps) {
    // One of the two for as long as the editor is mounted: a change from one
    // to the other would start the editor again.
    const [Monaco] = useState(() => loaded?.default ?? EditorOnceLoaded);
    return (
        // Right around the editor, so whatever stops it leaves the node, which
        // runs without it.
        <ErrorBoundary label="code editor">
            <Suspense fallback={<EditorLoading />}>
                <Monaco {...props} />
            </Suspense>
        </ErrorBoundary>
    );
}
