import React from "react";
import { render, screen, act } from "@testing-library/react";
import { ToastProvider, useToastContext, ToastVariant } from "../../providers/ToastProvider";
import { getByTooltip } from "../_support/tooltips";

/**
 * Regression coverage for the toast layering fix: dataset action feedback
 * must stay visible above the Dataset Catalog drawer and other overlays.
 *
 * The two guarantees that keep a toast on top are (1) it portals to <body>
 * so it escapes any ancestor stacking context, and (2) it uses the top of
 * the shared layering scale (--curio-z-toast). The numeric ordering of that
 * scale is enforced separately in tests/styles/zLayerScale.test.ts.
 */

// Fire a toast from a nested child so we exercise the real provider render.
function Trigger({ message, variant }: { message: string; variant?: ToastVariant }) {
  const { showToast } = useToastContext();
  return (
    <button onClick={() => showToast(message, variant)}>fire</button>
  );
}

function getNotificationRegion(): HTMLElement {
  const region = document.body.querySelector('[aria-label="Notifications"]');
  if (!region) throw new Error("toast container not found");
  return region as HTMLElement;
}

describe("ToastProvider", () => {
  it("portals the toast container to <body> so it escapes ancestor stacking contexts", () => {
    // Wrap the provider in an element that establishes its own stacking
    // context; the toast container must still land on document.body.
    const { container } = render(
      <div style={{ transform: "translateZ(0)", position: "relative", zIndex: 1 }}>
        <ToastProvider>
          <Trigger message="Registered dataset in the data catalog." variant="success" />
        </ToastProvider>
      </div>,
    );

    act(() => {
      screen.getByText("fire").click();
    });

    const region = getNotificationRegion();
    expect(region.parentElement).toBe(document.body);
    expect(container.contains(region)).toBe(false);
    expect(screen.getByText("Registered dataset in the data catalog.")).toBeInTheDocument();
  });

  it("places the toast layer at the top of the shared scale", () => {
    render(
      <ToastProvider>
        <Trigger message="hello" variant="info" />
      </ToastProvider>,
    );
    act(() => {
      screen.getByText("fire").click();
    });
    const region = getNotificationRegion();
    expect(region.style.zIndex).toBe("var(--curio-z-toast)");
  });

  it("exposes an aria-live region and escalates errors to role=alert", () => {
    render(
      <ToastProvider>
        <Trigger message="Import failed" variant="error" />
      </ToastProvider>,
    );
    const region = getNotificationRegion();
    expect(region).toHaveAttribute("aria-live", "polite");

    act(() => {
      screen.getByText("fire").click();
    });
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  // React-Bootstrap writes role="alert" and aria-live="assertive" on every
  // toast over the props it is given, so a "Saved" cut into what a screen
  // reader was saying, as an error does.
  it.each<[ToastVariant]>([["success"], ["info"], ["warning"]])(
    "announces a %s toast politely, as a status, not as an alert",
    (variant) => {
      render(
        <ToastProvider>
          <Trigger message="Saved the dataflow." variant={variant} />
        </ToastProvider>,
      );
      act(() => {
        screen.getByText("fire").click();
      });
      const toast = screen.getByRole("status");
      expect(toast).toHaveTextContent("Saved the dataflow.");
      expect(toast).toHaveAttribute("aria-live", "polite");
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();

      // A repeat renders the toast again, and it stays a status.
      act(() => {
        screen.getByText("fire").click();
      });
      expect(screen.getByRole("status")).toHaveAttribute("aria-live", "polite");
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    },
  );

  it.each<[ToastVariant]>([["success"], ["info"], ["warning"]])(
    "auto-dismisses a %s toast after 5s",
    (variant) => {
      jest.useFakeTimers();
      try {
        render(
          <ToastProvider>
            <Trigger message="Transient" variant={variant} />
          </ToastProvider>,
        );
        act(() => {
          screen.getByText("fire").click();
        });
        expect(screen.getByText("Transient")).toBeInTheDocument();
        act(() => {
          jest.advanceTimersByTime(5000);
        });
        expect(screen.queryByText("Transient")).not.toBeInTheDocument();
      } finally {
        jest.useRealTimers();
      }
    },
  );

  it("keeps an error toast up until the user closes it", () => {
    // An error reports something that went wrong and usually names what to do
    // about it - "brokenlib cannot be imported (ImportError: DLL load failed
    // ...)" is one of them. Five seconds is not enough to read that, let alone
    // act on it, and there is no history to go back to.
    jest.useFakeTimers();
    try {
      render(
        <ToastProvider>
          <Trigger message="brokenlib cannot be imported" variant="error" />
        </ToastProvider>,
      );
      act(() => {
        screen.getByText("fire").click();
      });
      act(() => {
        jest.advanceTimersByTime(60_000);
      });
      expect(screen.getByText("brokenlib cannot be imported")).toBeInTheDocument();
    } finally {
      jest.useRealTimers();
    }
  });

  it("still lets the user close an error toast", () => {
    // Staying up is only tolerable because there is a way out; without this the
    // change would leave every error on screen for the rest of the session.
    render(
      <ToastProvider>
        <Trigger message="Import failed" variant="error" />
      </ToastProvider>,
    );
    act(() => {
      screen.getByText("fire").click();
    });
    const close = screen.getByRole("button", { name: /close/i });
    act(() => {
      close.click();
    });
    expect(screen.queryByText("Import failed")).not.toBeInTheDocument();
  });

  it("says Close on hover over its X, as every close X does", () => {
    // An error stays until its X is clicked, so the X says what it does, in
    // the one Curio tooltip. React-Bootstrap's own X took no tooltip.
    render(
      <ToastProvider>
        <Trigger message="Import failed" variant="error" />
      </ToastProvider>,
    );
    act(() => {
      screen.getByText("fire").click();
      screen.getByText("fire").click();
    });
    const close = screen.getByRole("button", { name: "Close" });
    expect(getByTooltip(document.body, "Close")).toBe(close);
    // The X e2e knows: dismiss_toasts finds it by Bootstrap's class, which
    // draws it, and a dialog's X is told from it by its data-dismiss. It ends
    // the header, after the tally, where React-Bootstrap put its own.
    expect(close).toHaveClass("btn-close");
    expect(close).toHaveAttribute("data-dismiss", "toast");
    expect(close.parentElement).toHaveClass("toast-header");
    expect(close.parentElement?.lastElementChild).toBe(close);
  });

  // A failure that fans out reports itself once per occurrence. Stacking those
  // put five identical errors on screen, taller than the window - and since an
  // error stays until it is dismissed, the oldest sat clipped off the top with
  // its close button out of reach, undismissable by anyone.
  it("collapses a repeated message into one toast with a count", () => {
    render(
      <ToastProvider>
        <Trigger
          message="This browser does not expose WebGPU."
          variant="error"
        />
      </ToastProvider>,
    );
    act(() => {
      for (let i = 0; i < 5; i++) screen.getByText("fire").click();
    });

    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(
      screen.getByText("This browser does not expose WebGPU."),
    ).toBeInTheDocument();
    const tally = screen.getByTestId("toast-count");
    expect(tally).toHaveAttribute("data-tooltip", "Reported 5 times");
    expect(tally.textContent).toContain("5");
  });

  it("leaves a message that only happened once untallied", () => {
    render(
      <ToastProvider>
        <Trigger message="Import failed" variant="error" />
      </ToastProvider>,
    );
    act(() => {
      screen.getByText("fire").click();
    });
    expect(screen.queryByTestId("toast-count")).not.toBeInTheDocument();
  });

  it("keeps different failures apart", () => {
    // Collapsing is per message: two things going wrong is not one thing
    // going wrong twice.
    render(
      <ToastProvider>
        <Trigger message="brokenlib cannot be imported" variant="error" />
        <Trigger message="Could not reach the sandbox" variant="error" />
      </ToastProvider>,
    );
    const [first, second] = screen.getAllByText("fire");
    act(() => {
      first.click();
      second.click();
      first.click();
    });

    expect(screen.getAllByRole("alert")).toHaveLength(2);
    expect(screen.getByTestId("toast-count").textContent).toContain("2");
  });

  it("closes every occurrence behind the one the user closed", () => {
    render(
      <ToastProvider>
        <Trigger message="brokenlib cannot be imported" variant="error" />
      </ToastProvider>,
    );
    act(() => {
      for (let i = 0; i < 3; i++) screen.getByText("fire").click();
    });
    act(() => {
      screen.getByRole("button", { name: /close/i }).click();
    });

    expect(
      screen.queryByText("brokenlib cannot be imported"),
    ).not.toBeInTheDocument();
  });

  it("keeps the same element when an earlier occurrence expires", () => {
    // The toast is still on screen, so it must survive as the same DOM node:
    // a key that changes with group membership makes React tear it down and
    // build a new one, which drops keyboard focus from its close button to
    // <body> mid-interaction. jsdom sees the text either way, which is why
    // this asserts on node identity.
    jest.useFakeTimers();
    try {
      render(
        <ToastProvider>
          <Trigger message="Saved" variant="success" />
        </ToastProvider>,
      );
      act(() => {
        screen.getByText("fire").click();
      });
      act(() => {
        jest.advanceTimersByTime(3000);
        screen.getByText("fire").click();
      });

      const region = getNotificationRegion();
      const before = region.querySelector(".toast");
      const focusable = region.querySelector("button.btn-close") as HTMLElement;
      focusable.focus();

      // The first occurrence's five seconds are up; the second's are not.
      act(() => {
        jest.advanceTimersByTime(2000);
      });

      expect(screen.getByText("Saved")).toBeInTheDocument();
      expect(region.querySelector(".toast")).toBe(before);
      expect(document.activeElement).toBe(focusable);
    } finally {
      jest.useRealTimers();
    }
  });

  it("keeps a live toast in its slot when an earlier occurrence expires", () => {
    // The stack is positional: a toast that moves takes its close button out
    // from under a click already on its way there.
    jest.useFakeTimers();
    try {
      render(
        <ToastProvider>
          <Trigger message="Saved" variant="success" />
          <Trigger message="Export failed" variant="error" />
        </ToastProvider>,
      );
      const [saved, failed] = screen.getAllByText("fire");
      act(() => {
        saved.click();
      });
      act(() => {
        jest.advanceTimersByTime(1000);
        failed.click();
      });
      act(() => {
        jest.advanceTimersByTime(3000);
        saved.click();
      });

      const region = getNotificationRegion();
      const order = () =>
        Array.from(region.querySelectorAll(".toast-body")).map(
          (n) => n.textContent,
        );
      expect(order()).toEqual(["Saved", "Export failed"]);

      // The first "Saved" expires; the second is still live, and the error
      // between them never expires at all.
      act(() => {
        jest.advanceTimersByTime(1000);
      });
      expect(order()).toEqual(["Saved", "Export failed"]);
    } finally {
      jest.useRealTimers();
    }
  });

  it("counts back down as each occurrence expires", () => {
    // Occurrences are grouped for display, not merged: each keeps its own
    // five-second timer, so the tally follows what is still outstanding.
    jest.useFakeTimers();
    try {
      render(
        <ToastProvider>
          <Trigger message="Saved" variant="success" />
        </ToastProvider>,
      );
      act(() => {
        screen.getByText("fire").click();
      });
      act(() => {
        jest.advanceTimersByTime(3000);
        screen.getByText("fire").click();
      });
      expect(screen.getByTestId("toast-count").textContent).toContain("2");

      // The first one's five seconds are up; the second one's are not.
      act(() => {
        jest.advanceTimersByTime(2000);
      });
      expect(screen.getByText("Saved")).toBeInTheDocument();
      expect(screen.queryByTestId("toast-count")).not.toBeInTheDocument();

      act(() => {
        jest.advanceTimersByTime(3000);
      });
      expect(screen.queryByText("Saved")).not.toBeInTheDocument();
    } finally {
      jest.useRealTimers();
    }
  });
});
