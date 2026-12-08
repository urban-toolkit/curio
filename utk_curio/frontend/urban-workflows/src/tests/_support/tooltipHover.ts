/**
 * The pointer on an element and the one Curio tooltip it brings up, for a test
 * that mounts the TooltipLayer beside real components. The tooltip waits 400
 * ms, so the test runs on jest's fake timers (`jest.useFakeTimers()`), and
 * puts the layer's store back with `resetTooltipStore()` before the next test.
 *
 *   render(<TooltipLayer />);
 *   await restOn(screen.getByRole("button", { name: "Close" }));
 *   expect(tooltipOnScreen()?.textContent).toBe("Close");
 */
import { act, fireEvent } from "@testing-library/react";

const MOUSE = { pointerType: "mouse", isPrimary: true, pointerId: 1 };

/** The layer may place a tooltip in the animation frame after it decides to show it. */
const FRAME = 16;

/** The mouse comes to rest on *el*, and the wait for a tooltip and its frame pass. */
export async function restOn(el: Element): Promise<void> {
  fireEvent.pointerOver(el, MOUSE);
  fireEvent.pointerMove(el, { ...MOUSE, clientX: 10, clientY: 10 });
  await act(async () => {
    jest.advanceTimersByTime(400 + FRAME);
    for (let i = 0; i < 10; i += 1) await Promise.resolve();
  });
}

/** The one tooltip on screen, or null. */
export function tooltipOnScreen(): HTMLElement | null {
  const tips = Array.from(document.querySelectorAll<HTMLElement>('[role="tooltip"]'));
  expect(tips.length).toBeLessThanOrEqual(1);
  return tips[0] ?? null;
}
