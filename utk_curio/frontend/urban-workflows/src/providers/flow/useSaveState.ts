/**
 * What the top bar says of the open dataflow, and whether closing the tab
 * asks first.
 *
 * A canvas bound to the dataflow's doc saves nothing itself: the doc keeps
 * each change as it is made. It reads Saved once the server has every change
 * this tab made, Saving... while some are on their way, and Offline while the
 * tab cannot reach the server and changes wait in it. Saving... and Offline
 * show only once a change has waited a moment, so typing does not make the
 * bar flicker. Once the server refused a change of this tab's for good
 * (`DataflowDocProvider.refused`), it reads Not kept at once, and until the
 * page reloads. A canvas bound to no doc (a dataflow not saved yet, the
 * dashboard) reads Unsaved while it holds changes no one keeps. A hosted
 * guest's canvas of an example is bound to its own copy's doc, as an
 * account's is to its dataflow's.
 *
 * Closing or reloading the tab asks while changes wait: nothing is kept in the
 * browser across a reload. A tab whose change the server refused for good
 * asks nothing: it has said its changes are lost.
 */
import { useEffect, useRef, useState } from "react";

import type { DataflowDocProvider } from "../collab/docProvider";

export type SaveState = "saved" | "saving" | "offline" | "unsaved" | "refused";

type KeptState = Exclude<SaveState, "unsaved">;

/** How long a change waits before the bar says Saving... or Offline. */
export const SAVING_SHOWN_AFTER_MS = 800;

export interface SaveStateDeps {
    /** The doc the canvas is bound to, or null. */
    provider: DataflowDocProvider | null;
    /** Whether the tab's socket reaches the server. */
    connected: boolean;
    /** A canvas bound to no doc holds changes no one keeps. */
    projectDirty: boolean;
    /** When the dataflow was last saved, as its load or File > Save says. */
    projectSavedAt: Date | null;
}

export function useSaveState({ provider, connected, projectDirty, projectSavedAt }: SaveStateDeps): {
    /** What the bar shows. */
    state: SaveState;
    /** When the server last had every change, or the dataflow was last saved. */
    savedAt: Date | null;
    /** Whether changes of this tab's wait for the server now, shown or not. */
    pending: boolean;
} {
    const [shown, setShown] = useState<KeptState>("saved");
    const [pending, setPending] = useState(false);
    const [keptAt, setKeptAt] = useState<Date | null>(null);
    const shownRef = useRef<KeptState>("saved");
    const pendingRef = useRef(false);

    useEffect(() => {
        if (!provider) return;
        let alive = true;
        let waiting = false;
        let timer: ReturnType<typeof setTimeout> | null = null;
        const show = (next: KeptState) => {
            if (shownRef.current === next) return;
            shownRef.current = next;
            setShown(next);
        };
        const note = (next: boolean) => {
            if (pendingRef.current === next) return;
            pendingRef.current = next;
            if (!next) setKeptAt(new Date());
            setPending(next);
        };
        const check = () => {
            if (!alive) return;
            if (provider.refused) {
                // Nothing the server answers now keeps this tab's changes, so
                // there is nothing to wait for.
                if (timer) clearTimeout(timer);
                timer = null;
                note(true);
                show("refused");
                return;
            }
            if (provider.isKept()) {
                if (timer) clearTimeout(timer);
                timer = null;
                note(false);
                show("saved");
                return;
            }
            note(true);
            const waitingAs: KeptState = connected ? "saving" : "offline";
            if (shownRef.current !== "saved") show(waitingAs);
            else if (!timer) {
                timer = setTimeout(() => {
                    timer = null;
                    if (alive && !provider.isKept()) show(provider.refused ? "refused" : connected ? "saving" : "offline");
                }, SAVING_SHOWN_AFTER_MS);
            }
            if (waiting || !connected) return;
            waiting = true;
            void provider.whenKept().then(() => {
                waiting = false;
                check();
            });
        };
        // This tab's own changes: the provider has sent them by now, as it
        // listens first.
        const onUpdate = (_update: Uint8Array, origin: unknown) => {
            if (origin !== provider) check();
        };
        provider.doc.on("update", onUpdate);
        check();
        return () => {
            alive = false;
            if (timer) clearTimeout(timer);
            provider.doc.off("update", onUpdate);
        };
    }, [provider, connected]);

    if (!provider) {
        return {
            state: projectDirty || !projectSavedAt ? "unsaved" : "saved",
            savedAt: projectSavedAt,
            pending: projectDirty,
        };
    }
    return { state: shown, savedAt: keptAt ?? projectSavedAt, pending };
}

/** Whether the page's next close asks nothing (`letPageClose`). */
let closesUnasked = false;

/**
 * The page's next close asks nothing: a move inside Curio that loads a page
 * has asked about unsaved work already, in the page's own dialog
 * (`useLeaveGuard`). Its next close alone, so a page that stays, its load
 * stopped, asks when it is closed after that.
 */
export function letPageClose(): void {
    closesUnasked = true;
    // The guard's listener, there before this one, has read it by then: the
    // window's listeners run in the order they were added.
    window.addEventListener("beforeunload", () => { closesUnasked = false; }, { once: true });
}

/**
 * Closing or reloading the tab asks while changes wait: a bound canvas's that
 * the server does not have yet (read as the tab closes), or a canvas bound to
 * no doc that holds changes no one keeps. A bound canvas whose change the
 * server refused for good asks nothing: its toast has said its changes are
 * lost and offered the reload, and goes once its Reload is clicked, so a
 * question cancelled there would leave the tab with no sign of it.
 */
export function useLeavePageGuard(provider: DataflowDocProvider | null, projectDirty: boolean): void {
    useEffect(() => {
        if (!provider && !projectDirty) return;
        const handler = (e: BeforeUnloadEvent) => {
            if (closesUnasked) return;
            if (provider ? provider.isKept() || provider.refused : !projectDirty) return;
            e.preventDefault();
            e.returnValue = "";
        };
        window.addEventListener("beforeunload", handler);
        return () => window.removeEventListener("beforeunload", handler);
    }, [provider, projectDirty]);
}
