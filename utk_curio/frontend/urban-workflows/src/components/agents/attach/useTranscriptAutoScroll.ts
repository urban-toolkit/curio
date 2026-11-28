import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

/** How close to the bottom (px) still counts as "at the bottom" — tolerant of
 * fractional scroll positions at non-100% browser zoom. */
const BOTTOM_THRESHOLD_PX = 48;

/** How long a jump's smooth scroll gets to land before the guarantee snaps
 * (dev/79): native smooth scrolls are canceled by ANY user wheel input, and a
 * trackpad flick keeps emitting momentum wheel events for ~1–2s — without a
 * deadline the jump can silently die partway. */
const JUMP_FLIGHT_MS = 450;

export interface TranscriptAutoScroll {
  /** Attach to the scrollable transcript container. */
  containerRef: React.RefObject<HTMLDivElement | null>;
  /** False while the user has scrolled away from the bottom (drives the
   * "Jump to latest" button); updates only on pinned↔detached transitions. */
  atBottom: boolean;
  /** Items landed since the user scrolled away (dev/83) — 0 while pinned or
   * when `itemCount` is not provided. Feeds the jump pill's "N new" label. */
  unreadCount: number;
  /** Smooth-scroll to the newest message and re-engage auto-follow
   * (instant under prefers-reduced-motion). Arrival is guaranteed: if the
   * native animation is canceled (trackpad momentum), a deadline snap lands
   * it. */
  jumpToLatest: () => void;
  /** Instantly re-pin to the bottom regardless of position — for explicit
   * bottom-engagement moments like the user sending a message. */
  pinToLatest: () => void;
}

const isNearBottom = (el: HTMLElement) =>
  el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_THRESHOLD_PX;

/**
 * Follow-at-bottom auto-scroll for chat transcripts (memo dev/75, race fixes
 * memo dev/79).
 *
 * The transcript follows new content ONLY while the user is already at (or
 * near) the bottom. Scrolling up detaches auto-follow — streamed chunks keep
 * accumulating below without moving the viewport. Follow resumes when the
 * user returns to the bottom or calls `jumpToLatest`.
 *
 * The pinned flag lives in a ref (streaming replaces the last turn on every
 * SSE chunk — per-chunk re-renders from scroll tracking are not acceptable);
 * `atBottom` state changes only when the flag actually flips.
 *
 * Detach is EAGER (dev/79): browsers coalesce scroll events and dispatch them
 * after queued tasks, so during streaming the next chunk's layout effect runs
 * BEFORE the scroll event that would report the user's wheel-up — waiting for
 * the scroll event means the chunk re-pins over the user's scroll every time.
 * User input that expresses "leave the bottom" therefore unpins synchronously
 * in the input handler itself; a false positive (a nudge still within the
 * threshold) is re-pinned by the next scroll event.
 *
 * A scroll event is read where the transcript stands when it is told, on the
 * frame after the scroll, so after what changed meanwhile. The browser
 * scrolls the transcript itself when its box grows (it clamps the place at
 * the new bottom). When the box shrinks again before the event is told (a
 * line above the transcript comes back taller), the event would read a
 * reader who never moved as one who left the bottom. So while pinned, a
 * scroll event is told late, and the transcript follows to its new bottom,
 * when it finds the transcript where this hook last saw it (nothing moved
 * since), or its box at another size than this hook last saw. The second
 * is a clamp at a layout a script forced between frames (this hook's own
 * read as a turn lands, or a check of what is on screen): the observer
 * below reports a change of size only on a frame, after that frame's scroll
 * events, so no report said where that clamp left the transcript. A scroll
 * that moved it while its box kept its size (the reader's, or one into a
 * card) is read as it is.
 *
 * While it follows, the transcript is out of the browser's scroll anchoring
 * (`overflow-anchor: none`). With anchoring on, a clamp leaves the browser's
 * anchor lower in the box than it was, and the next layout with room moves
 * the place back by as much: a scroll no reader made, while the box keeps
 * the size this hook saw. When a script forces that layout between frames,
 * the scroll is told before the observer reports what else the layout
 * changed (the newest card grown as a listing of the agents lands, outside
 * the turns), and this hook read the transcript, short of its new bottom,
 * as a reader who left it. So while following, this hook keeps the bottom
 * itself: the observer below watches every child of the transcript, and
 * follows a card above the newest turn that changes size, which anchoring
 * followed before. Once the reader leaves the bottom, anchoring is back and
 * keeps their place.
 */
export function useTranscriptAutoScroll({
  content,
  resetKey,
  ready = true,
  itemCount,
}: {
  /** Value that changes whenever transcript content changes (turns/messages
   * array — its reference changes per streamed chunk). */
  content: unknown;
  /** Changing this force-re-pins (e.g. switching to another agent's chat). */
  resetKey?: unknown;
  /** False while history hydrates; flipping true force-pins once. */
  ready?: boolean;
  /** Number of transcript items (turns), NOT content: chunk growth replaces
   * the last turn without changing it, so `unreadCount` counts whole landed
   * messages — never streamed chunks (dev/83). Omit → unreadCount stays 0. */
  itemCount?: number;
}): TranscriptAutoScroll {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const pinnedRef = useRef(true);
  /** True while a scroll we initiated is (or may still be) in flight, so the
   * scroll events it fires — including a smooth animation's intermediate
   * "not at bottom" positions — are never read as the user detaching. */
  const suppressScrollSignal = useRef(false);
  /** Non-null while a jump's landing guarantee is armed (the deadline timer).
   * While armed, user-intent handlers stand down: trackpad momentum arriving
   * right after the click must not cancel the user's explicit jump. */
  const jumpFlightTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [atBottom, setAtBottom] = useState(true);
  /** Mirror of `itemCount` so event handlers read the current value without
   * re-subscribing; the snapshot below happens inside those handlers. */
  const itemCountRef = useRef<number | null>(itemCount ?? null);
  itemCountRef.current = itemCount ?? null;
  /** Item count captured at the pinned→detached moment — the unread baseline. */
  const [countAtDetach, setCountAtDetach] = useState<number | null>(null);
  /** Where the transcript stood when this hook last saw it: after a scroll
   * it made, at each scroll event it read, and at each change of size the
   * observer reported. */
  const seenTopRef = useRef<number | null>(null);
  /** How tall its box was then. */
  const seenHeightRef = useRef<number | null>(null);
  const noteWhereItStands = useCallback((el: HTMLElement) => {
    seenTopRef.current = el.scrollTop;
    seenHeightRef.current = el.clientHeight;
  }, []);

  /** The transcript out of the browser's scroll anchoring while it follows,
   * in it once the reader leaves the bottom (the docstring says why). */
  const anchorWhile = useCallback((pinned: boolean) => {
    const el = containerRef.current;
    if (el) el.style.overflowAnchor = pinned ? "none" : "";
  }, []);

  const setPinned = useCallback((pinned: boolean) => {
    if (!pinned && pinnedRef.current) {
      // Pinned→detached transition: snapshot the count so unreadCount counts
      // only items landing AFTER this moment. Repeated detached-state calls
      // (per-scroll position checks) never move the baseline.
      setCountAtDetach(itemCountRef.current);
    }
    if (pinned !== pinnedRef.current) anchorWhile(pinned);
    pinnedRef.current = pinned;
    setAtBottom(pinned); // same-value updates bail out — no per-scroll churn
  }, [anchorWhile]);

  const endJumpFlight = useCallback(() => {
    if (jumpFlightTimer.current !== null) {
      clearTimeout(jumpFlightTimer.current);
      jumpFlightTimer.current = null;
    }
  }, []);

  const scrollToBottom = useCallback((behavior: ScrollBehavior) => {
    const el = containerRef.current;
    if (!el) return;
    const target = el.scrollHeight - el.clientHeight;
    // Only a write that will actually move fires a scroll event; suppressing
    // around a no-op write would swallow the NEXT genuine user scroll.
    if (Math.abs(el.scrollTop - target) < 1) return;
    suppressScrollSignal.current = true;
    if (typeof el.scrollTo === "function") {
      el.scrollTo({ top: target, behavior });
    } else {
      el.scrollTop = target; // jsdom has no scrollTo
    }
    noteWhereItStands(el);
  }, [noteWhereItStands]);

  const pinToLatest = useCallback(() => {
    setPinned(true);
    scrollToBottom("auto");
  }, [setPinned, scrollToBottom]);

  const jumpToLatest = useCallback(() => {
    const reduceMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setPinned(true);
    if (reduceMotion) {
      scrollToBottom("auto");
      return;
    }
    endJumpFlight();
    scrollToBottom("smooth");
    // Landing guarantee (dev/79): if the native animation died (momentum
    // wheel input cancels it) the deadline lands the jump with an instant
    // snap. A scroll event arriving near the bottom disarms this early.
    jumpFlightTimer.current = setTimeout(() => {
      jumpFlightTimer.current = null;
      const el = containerRef.current;
      if (!el || !pinnedRef.current || isNearBottom(el)) return;
      suppressScrollSignal.current = true;
      // Direct write, not scrollTo: the snap must land even where a smooth
      // engine is wedged; instant assignment cannot be canceled.
      el.scrollTop = el.scrollHeight - el.clientHeight;
    }, JUMP_FLIGHT_MS);
  }, [setPinned, scrollToBottom, endJumpFlight]);

  // Pinned/detached tracking. Handlers for input that expresses "leave the
  // bottom" detach EAGERLY (synchronously) — see the hook docstring — and any
  // genuine user input clears the suppress flag so a user scrolling right
  // after our programmatic scroll still wins. All of them stand down while a
  // jump flight is armed.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (jumpFlightTimer.current !== null) return; // momentum can't cancel a jump
      suppressScrollSignal.current = false;
      if (e.deltaY < 0) setPinned(false); // wheel-up = explicit detach
    };
    const onTouchMove = () => {
      if (jumpFlightTimer.current !== null) return;
      suppressScrollSignal.current = false;
      // Direction is unknowable here; detach and let the next scroll event
      // re-pin if the position is in fact still near the bottom.
      setPinned(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (jumpFlightTimer.current !== null) return;
      suppressScrollSignal.current = false;
      if (e.key === "ArrowUp" || e.key === "PageUp" || e.key === "Home") {
        setPinned(false);
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      if (jumpFlightTimer.current !== null) return;
      suppressScrollSignal.current = false;
      // A drag can only scroll from the scrollbar gutter — the one pointer
      // target on the container itself past clientWidth (LTR-only app).
      // Content clicks (text selection) stay position-driven.
      if (e.target === el && e.offsetX >= el.clientWidth) setPinned(false);
    };
    const onScroll = () => {
      if (suppressScrollSignal.current) {
        // Our own scroll (or its animation) — never a detach. Once it lands
        // at the bottom the signal (and any jump flight) is done.
        if (isNearBottom(el)) {
          suppressScrollSignal.current = false;
          endJumpFlight();
        }
        setPinned(true);
        noteWhereItStands(el);
        return;
      }
      const toldLate = seenTopRef.current !== null && Math.abs(el.scrollTop - seenTopRef.current) < 1;
      // The box is not the size this hook last saw: the observer reports that
      // change only after this event, and the browser may have scrolled for it.
      const resized = seenHeightRef.current !== null && Math.abs(el.clientHeight - seenHeightRef.current) >= 1;
      if (pinnedRef.current && (toldLate || resized) && !isNearBottom(el)) {
        // The transcript is where this hook last saw it, or its box changed
        // size since: the scroll told is the browser's, made for a change of
        // size, and the reader never left the bottom.
        scrollToBottom("auto");
        noteWhereItStands(el);
        return;
      }
      setPinned(isNearBottom(el));
      noteWhereItStands(el);
    };
    el.addEventListener("wheel", onWheel, { passive: true });
    el.addEventListener("touchmove", onTouchMove, { passive: true });
    el.addEventListener("pointerdown", onPointerDown, { passive: true });
    el.addEventListener("keydown", onKeyDown);
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      el.removeEventListener("wheel", onWheel);
      el.removeEventListener("touchmove", onTouchMove);
      el.removeEventListener("pointerdown", onPointerDown);
      el.removeEventListener("keydown", onKeyDown);
      el.removeEventListener("scroll", onScroll);
    };
  }, [setPinned, endJumpFlight, scrollToBottom, noteWhereItStands]);

  // A pending landing-guarantee timer must not outlive the component.
  useEffect(() => endJumpFlight, [endJumpFlight]);

  // Opening/switching a chat (and history hydration completing) always lands
  // pinned at the newest turn — a previous chat's detached state never leaks.
  useLayoutEffect(() => {
    if (!ready) return;
    anchorWhile(true);
    setPinned(true);
    scrollToBottom("auto");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetKey, ready]);

  // Follow content growth only while pinned — instant, not smooth (a smooth
  // scroll lags per-chunk streaming and stutters). Layout effect so the pin
  // happens before paint (no one-frame flash of the unscrolled position).
  useLayoutEffect(() => {
    if (!ready) return;
    if (pinnedRef.current) scrollToBottom("auto");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [content, ready]);

  // Late layout growth React deps can't see (markdown images, panel resize):
  // re-pin while pinned; while detached the observer must NOT scroll.
  useEffect(() => {
    if (typeof ResizeObserver === "undefined") return; // jsdom
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      if (pinnedRef.current) scrollToBottom("auto");
      // Where a change of size left it: the browser may tell its own scroll
      // for that change only after the next one.
      noteWhereItStands(el);
    });
    ro.observe(el);
    // Every turn: the newest is where streamed markdown grows after render,
    // and a card above it can change size as what it shows lands (a plan's
    // states, a listing's record), which anchoring no longer follows while
    // the transcript follows its newest turn.
    for (const child of Array.from(el.children)) ro.observe(child);
    return () => ro.disconnect();
  }, [content, ready, scrollToBottom, noteWhereItStands]);

  // Pure render-time derivation — no effect, no extra state updates on content
  // churn (the dev/75 zero-per-chunk contract): every re-pin path resets it to
  // 0 through `atBottom`, and chunk growth can't move it because it keys off
  // the item COUNT, not the content reference.
  const unreadCount =
    atBottom || itemCount == null || countAtDetach == null
      ? 0
      : Math.max(0, itemCount - countAtDetach);

  return { containerRef, atBottom, unreadCount, jumpToLatest, pinToLatest };
}
