import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

/** How close to the bottom (px) still counts as "at the bottom" — tolerant of
 * fractional scroll positions at non-100% browser zoom. */
const BOTTOM_THRESHOLD_PX = 48;

/** How long a jump's smooth scroll gets to land before the guarantee snaps
 * (dev/79): native smooth scrolls are canceled by ANY user wheel input, and a
 * trackpad flick keeps emitting momentum wheel events for ~1–2s — without a
 * deadline the jump can silently die partway. */
const JUMP_FLIGHT_MS = 450;

// DIAGNOSTIC ONLY (tmp/chat-follow-diag): every decision of the hook, with
// where the transcript stood when it made it. Layout is read only where the
// hook reads it anyway.
type Trace = Record<string, unknown>;
function trace(kind: string, el: HTMLElement | null, extra: Trace = {}) {
  const w = window as unknown as { __curioFollowLog?: Trace[] };
  if (!w.__curioFollowLog) return;
  w.__curioFollowLog.push({
    t: Math.round(performance.now() * 10) / 10,
    kind,
    ...(el ? { top: Math.round(el.scrollTop), sh: el.scrollHeight, ch: el.clientHeight } : {}),
    ...extra,
  });
}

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

export function useTranscriptAutoScroll({
  content,
  resetKey,
  ready = true,
  itemCount,
}: {
  content: unknown;
  resetKey?: unknown;
  ready?: boolean;
  itemCount?: number;
}): TranscriptAutoScroll {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const pinnedRef = useRef(true);
  const suppressScrollSignal = useRef(false);
  const jumpFlightTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [atBottom, setAtBottom] = useState(true);
  const itemCountRef = useRef<number | null>(itemCount ?? null);
  itemCountRef.current = itemCount ?? null;
  const [countAtDetach, setCountAtDetach] = useState<number | null>(null);
  const seenTopRef = useRef<number | null>(null);
  const seenHeightRef = useRef<number | null>(null);
  const noteWhereItStands = useCallback((el: HTMLElement) => {
    seenTopRef.current = el.scrollTop;
    seenHeightRef.current = el.clientHeight;
  }, []);

  // DIAGNOSTIC: which fix runs, from the page (main, anchor, full).
  const fixMode = () => (window as unknown as { __curioFollowFix?: string }).__curioFollowFix || "main";
  const anchorWhile = useCallback((pinned: boolean) => {
    const el = containerRef.current;
    if (!el || fixMode() === "main") return;
    el.style.overflowAnchor = pinned ? "none" : "";
    trace("anchoring", null, { off: pinned });
  }, []);

  const setPinned = useCallback((pinned: boolean) => {
    if (pinned !== pinnedRef.current) trace(pinned ? "pin" : "detach", null, { items: itemCountRef.current });
    if (!pinned && pinnedRef.current) {
      setCountAtDetach(itemCountRef.current);
    }
    if (pinned !== pinnedRef.current) anchorWhile(pinned);
    pinnedRef.current = pinned;
    setAtBottom(pinned);
  }, [anchorWhile]);

  const endJumpFlight = useCallback(() => {
    if (jumpFlightTimer.current !== null) {
      clearTimeout(jumpFlightTimer.current);
      jumpFlightTimer.current = null;
    }
  }, []);

  const scrollToBottom = useCallback((behavior: ScrollBehavior, why = "") => {
    const el = containerRef.current;
    if (!el) return;
    const target = el.scrollHeight - el.clientHeight;
    const moves = Math.abs(el.scrollTop - target) >= 1;
    trace("toBottom", el, { why, target, moves, seenTop: seenTopRef.current, seenH: seenHeightRef.current });
    if (!moves) return;
    suppressScrollSignal.current = true;
    if (typeof el.scrollTo === "function") {
      el.scrollTo({ top: target, behavior });
    } else {
      el.scrollTop = target;
    }
    noteWhereItStands(el);
  }, [noteWhereItStands]);

  const pinToLatest = useCallback(() => {
    setPinned(true);
    scrollToBottom("auto", "pinToLatest");
  }, [setPinned, scrollToBottom]);

  const jumpToLatest = useCallback(() => {
    const reduceMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    setPinned(true);
    if (reduceMotion) {
      scrollToBottom("auto", "jump");
      return;
    }
    endJumpFlight();
    scrollToBottom("smooth", "jump");
    jumpFlightTimer.current = setTimeout(() => {
      jumpFlightTimer.current = null;
      const el = containerRef.current;
      if (!el || !pinnedRef.current || isNearBottom(el)) return;
      suppressScrollSignal.current = true;
      el.scrollTop = el.scrollHeight - el.clientHeight;
    }, JUMP_FLIGHT_MS);
  }, [setPinned, scrollToBottom, endJumpFlight]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    (window as unknown as { __curioTranscript?: HTMLElement }).__curioTranscript = el;
    const onWheel = (e: WheelEvent) => {
      trace("wheel", null, { dy: e.deltaY });
      if (jumpFlightTimer.current !== null) return;
      suppressScrollSignal.current = false;
      if (e.deltaY < 0) setPinned(false);
    };
    const onTouchMove = () => {
      trace("touch", null);
      if (jumpFlightTimer.current !== null) return;
      suppressScrollSignal.current = false;
      setPinned(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      trace("key", null, { key: e.key });
      if (jumpFlightTimer.current !== null) return;
      suppressScrollSignal.current = false;
      if (e.key === "ArrowUp" || e.key === "PageUp" || e.key === "Home") {
        setPinned(false);
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      trace("pointer", null, { onEl: e.target === el, x: e.offsetX });
      if (jumpFlightTimer.current !== null) return;
      suppressScrollSignal.current = false;
      if (e.target === el && e.offsetX >= el.clientWidth) setPinned(false);
    };
    const onScroll = () => {
      const base = {
        suppress: suppressScrollSignal.current,
        pinned: pinnedRef.current,
        seenTop: seenTopRef.current,
        seenH: seenHeightRef.current,
      };
      if (suppressScrollSignal.current) {
        trace("scroll", el, { ...base, read: "own" });
        if (isNearBottom(el)) {
          suppressScrollSignal.current = false;
          endJumpFlight();
        }
        setPinned(true);
        noteWhereItStands(el);
        return;
      }
      const toldLate = seenTopRef.current !== null && Math.abs(el.scrollTop - seenTopRef.current) < 1;
      const resized = seenHeightRef.current !== null && Math.abs(el.clientHeight - seenHeightRef.current) >= 1;
      if (pinnedRef.current && (toldLate || resized) && !isNearBottom(el)) {
        trace("scroll", el, { ...base, toldLate, resized, read: "browser-follow" });
        scrollToBottom("auto", "scroll-told-late");
        noteWhereItStands(el);
        return;
      }
      trace("scroll", el, { ...base, toldLate, resized, near: isNearBottom(el), read: "position" });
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

  useEffect(() => endJumpFlight, [endJumpFlight]);

  useLayoutEffect(() => {
    if (!ready) return;
    trace("resetPin", null);
    anchorWhile(true);
    setPinned(true);
    scrollToBottom("auto", "reset");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetKey, ready]);

  useLayoutEffect(() => {
    if (!ready) return;
    trace("content", null, { pinned: pinnedRef.current, items: itemCountRef.current });
    if (pinnedRef.current) scrollToBottom("auto", "content");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [content, ready]);

  useEffect(() => {
    if (typeof ResizeObserver === "undefined") return;
    const el = containerRef.current;
    if (!el) return;
    const last = el.lastElementChild;
    const ro = new ResizeObserver((entries) => {
      trace("ro", el, {
        pinned: pinnedRef.current,
        who: entries
          .map((e) => (e.target === el ? "box" : e.target === last ? "last" : "child") + ":" + Math.round(e.contentRect.height))
          .join(","),
      });
      if (pinnedRef.current) scrollToBottom("auto", "ro");
      noteWhereItStands(el);
    });
    ro.observe(el);
    if (fixMode() === "full") {
      for (const child of Array.from(el.children)) ro.observe(child);
    } else if (last) {
      ro.observe(last);
    }
    return () => ro.disconnect();
  }, [content, ready, scrollToBottom, noteWhereItStands]);

  const unreadCount =
    atBottom || itemCount == null || countAtDetach == null
      ? 0
      : Math.max(0, itemCount - countAtDetach);

  return { containerRef, atBottom, unreadCount, jumpToLatest, pinToLatest };
}
