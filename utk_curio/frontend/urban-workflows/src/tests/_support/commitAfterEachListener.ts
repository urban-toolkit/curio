import { flushSync } from "react-dom";

/** Each keydown listener as it was added, by the listener its caller gave. */
const committing = new WeakMap<EventListenerOrEventListenerObject, EventListener>();

/**
 * What a browser does between the listeners of one keydown, for a jsdom test.
 * One Escape reaches every listener on `window` or `document` in turn, and in
 * a browser React commits what one listener did before the next one runs (a
 * trusted event drains the microtasks after each listener). jsdom runs every
 * listener first. So from the call on, every keydown listener added on
 * *target* commits what it did as it returns (`flushSync`), as a browser's
 * microtask checkpoint after a listener does. Returns the undo.
 */
export function commitAfterEachListener(target: Window | Document): () => void {
  const add: EventTarget["addEventListener"] = target.addEventListener;
  const remove: EventTarget["removeEventListener"] = target.removeEventListener;
  const asAdded = (listener: EventListenerOrEventListenerObject): EventListener => {
    let wrapped = committing.get(listener);
    if (!wrapped) {
      wrapped = (event: Event) => {
        if (typeof listener === "function") listener.call(target, event);
        else listener.handleEvent(event);
        flushSync(() => {});
      };
      committing.set(listener, wrapped);
    }
    return wrapped;
  };
  Object.defineProperty(target, "addEventListener", {
    configurable: true,
    writable: true,
    value: (type: string, listener: EventListenerOrEventListenerObject | null, options?: boolean | AddEventListenerOptions) =>
      add.call(target, type, type === "keydown" && listener ? asAdded(listener) : listener, options),
  });
  Object.defineProperty(target, "removeEventListener", {
    configurable: true,
    writable: true,
    value: (type: string, listener: EventListenerOrEventListenerObject | null, options?: boolean | EventListenerOptions) =>
      remove.call(target, type, type === "keydown" && listener ? committing.get(listener) ?? listener : listener, options),
  });
  return () => {
    Object.defineProperty(target, "addEventListener", { configurable: true, writable: true, value: add });
    Object.defineProperty(target, "removeEventListener", { configurable: true, writable: true, value: remove });
  };
}
