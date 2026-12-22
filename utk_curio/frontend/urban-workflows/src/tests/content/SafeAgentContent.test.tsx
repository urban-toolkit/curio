import React from "react";
import { render, screen, fireEvent, act, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { sanitizeAgentUrl } from "../../services/agents";
import { SafeAgentContent } from "../../components/agents/content/SafeAgentContent";
import { AgentChatCard } from "../../components/agents/content/AgentChatCard";

describe("sanitizeAgentUrl (REQ-SEC-002 URL policy)", () => {
  it("allows http(s) and mailto", () => {
    expect(sanitizeAgentUrl("https://example.com/x")).toBe("https://example.com/x");
    expect(sanitizeAgentUrl("http://example.com")).toBe("http://example.com");
    expect(sanitizeAgentUrl("mailto:a@b.c")).toBe("mailto:a@b.c");
  });

  it("neutralizes unsafe schemes", () => {
    for (const bad of [
      "javascript:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "vbscript:msgbox",
      "file:///etc/passwd",
      "blob:https://x",
      " \tjavascript:alert(1)",
      "JAVASCRIPT:alert(1)",
    ]) {
      expect(sanitizeAgentUrl(bad)).toBeUndefined();
    }
  });

  it("keeps relative URLs (they resolve to the app origin)", () => {
    expect(sanitizeAgentUrl("/docs/page")).toBe("/docs/page");
  });
});

describe("SafeAgentContent (hostile-content fixtures, RISK-RENDER-001)", () => {
  it("renders ordinary markdown", () => {
    const { container } = render(
      <SafeAgentContent text={"Some **bold** text and `code`.\n\n- item"} />,
    );
    expect(container.querySelector("strong")?.textContent).toBe("bold");
    expect(container.querySelector("code")?.textContent).toBe("code");
    expect(container.querySelector("li")?.textContent).toBe("item");
  });

  it("never renders raw HTML or scripts", () => {
    const { container } = render(
      <SafeAgentContent
        text={'Hello <script>window.__pwned = true;</script><img src=x onerror="window.__pwned2=true">'}
      />,
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect((window as unknown as { __pwned?: boolean }).__pwned).toBeUndefined();
    expect((window as unknown as { __pwned2?: boolean }).__pwned2).toBeUndefined();
  });

  it("neutralizes javascript: links but keeps the link text", () => {
    const { container } = render(<SafeAgentContent text={"[click me](javascript:alert(1))"} />);
    const anchors = Array.from(container.querySelectorAll("a"));
    expect(anchors.every((a) => !a.getAttribute("href"))).toBe(true);
    expect(container.textContent).toContain("click me");
  });

  it("safe links open in a new tab with noopener", () => {
    const { container } = render(<SafeAgentContent text={"[docs](https://example.com)"} />);
    const a = container.querySelector("a");
    expect(a?.getAttribute("href")).toBe("https://example.com");
    expect(a?.getAttribute("target")).toBe("_blank");
    expect(a?.getAttribute("rel")).toContain("noopener");
  });

  it("marks a new-tab link with the arrow every new-tab link carries", () => {
    render(<SafeAgentContent text={"[docs](https://example.com)"} />);
    expect(screen.getByRole("link", { name: "docs ↗" })).toHaveAttribute("target", "_blank");
  });

  it("sends a link to a Curio page through the router, in the same tab", () => {
    // It opened in a new tab as a raw href, which skipped the router's base
    // path and the unsaved-changes question every other in-app link asks.
    const onInternalLink = jest.fn();
    render(
      <MemoryRouter>
        <SafeAgentContent
          text={"See [Bike Routes](/catalog/data/imported.bikes)."}
          onInternalLink={onInternalLink}
        />
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: "Bike Routes" });
    expect(link).toHaveAttribute("href", "/catalog/data/imported.bikes");
    expect(link).not.toHaveAttribute("target");
    fireEvent.click(link);
    expect(onInternalLink).toHaveBeenCalledWith("/catalog/data/imported.bikes");
  });

  it("treats an absolute URL on this origin as a Curio page too", () => {
    const onInternalLink = jest.fn();
    render(
      <MemoryRouter>
        <SafeAgentContent
          text={`[flow](${window.location.origin}/dataflow/abc?x=1)`}
          onInternalLink={onInternalLink}
        />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("link", { name: "flow" }));
    expect(onInternalLink).toHaveBeenCalledWith("/dataflow/abc?x=1");
  });

  it("leaves a new-tab click on a Curio link to the browser", () => {
    const onInternalLink = jest.fn();
    render(
      <MemoryRouter>
        <SafeAgentContent text={"[x](/projects)"} onInternalLink={onInternalLink} />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("link", { name: "x" }), { metaKey: true });
    expect(onInternalLink).not.toHaveBeenCalled();
  });

  it("drops images whose src was sanitized away", () => {
    const { container } = render(<SafeAgentContent text={"![x](javascript:alert(1))"} />);
    expect(container.querySelector("img")).toBeNull();
  });

  it("renders code fences as inert text", () => {
    const { container } = render(
      <SafeAgentContent text={'```html\n<script>alert(1)</script>\n```'} />,
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("pre")?.textContent).toContain("<script>");
  });
});

describe("SafeAgentContent tables", () => {
  const TABLE = [
    "Two buildings stand out:",
    "",
    "| Building | Height (m) | Checked |",
    "|---|---:|---|",
    "| B-104 | 212 | 2026-12-18 |",
    "| B-087 | 187 | 2026-12-17 |",
    "",
    "Both are on the map.",
  ].join("\n");

  /** A table's words, row by row. */
  const rowsOf = (table: HTMLElement) =>
    within(table)
      .getAllByRole("row")
      .map((row) => Array.from(row.children, (cell) => cell.textContent));

  it("draws a table with its headings and cells, in a box of its own", () => {
    const { container } = render(<SafeAgentContent text={TABLE} />);
    // The box scrolls sideways, so the keyboard reaches it and it has a name.
    const box = screen.getByRole("group", { name: "Table" });
    expect(box).toHaveAttribute("tabindex", "0");
    const table = within(box).getByRole("table");
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((heading) => heading.textContent),
    ).toEqual(["Building", "Height (m)", "Checked"]);
    expect(rowsOf(table).slice(1)).toEqual([
      ["B-104", "212", "2026-12-18"],
      ["B-087", "187", "2026-12-17"],
    ]);
    // The words around it stay paragraphs, and none of its bars show.
    expect(Array.from(container.querySelectorAll("p"), (p) => p.textContent)).toEqual([
      "Two buildings stand out:",
      "Both are on the map.",
    ]);
    expect(container.textContent).not.toContain("|");
  });

  it("draws a table written right under a sentence, with no blank line between", () => {
    const { container } = render(
      <SafeAgentContent text={"The tallest:\n| Building | Floors |\n|---|---|\n| B-104 | 54 |"} />,
    );
    expect(container.querySelector("p")?.textContent).toBe("The tallest:");
    expect(rowsOf(screen.getByRole("table"))).toEqual([
      ["Building", "Floors"],
      ["B-104", "54"],
    ]);
  });

  it("lines each column up as the agent wrote it", () => {
    render(
      <SafeAgentContent
        text={"| Left | Right | Middle | None |\n|:---|---:|:---:|---|\n| a | 1 | b | c |"}
      />,
    );
    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(2);
    for (const row of rows) {
      expect(Array.from(row.children, (cell) => (cell as HTMLElement).style.textAlign)).toEqual([
        "left",
        "right",
        "center",
        "",
      ]);
    }
  });

  it("draws bold, code and links in a cell as in a paragraph", () => {
    const onInternalLink = jest.fn();
    render(
      <MemoryRouter>
        <SafeAgentContent
          text={[
            "| Column | From | In Curio |",
            "|---|---|---|",
            "| **height** in `buildings` | [the portal](https://example.com) | [Bike Routes](/catalog/data/imported.bikes) |",
          ].join("\n")}
          onInternalLink={onInternalLink}
        />
      </MemoryRouter>,
    );
    const [, row] = screen.getAllByRole("row");
    expect(row.querySelector("td strong")?.textContent).toBe("height");
    expect(row.querySelector("td code")?.textContent).toBe("buildings");
    const outside = within(row).getByRole("link", { name: "the portal ↗" });
    expect(outside).toHaveAttribute("href", "https://example.com");
    expect(outside).toHaveAttribute("target", "_blank");
    expect(outside.getAttribute("rel")).toContain("noopener");
    // A Curio page still goes through the router, in the same tab.
    const inside = within(row).getByRole("link", { name: "Bike Routes" });
    expect(inside).not.toHaveAttribute("target");
    fireEvent.click(inside);
    expect(onInternalLink).toHaveBeenCalledWith("/catalog/data/imported.bikes");
  });

  it("keeps HTML in a cell as text and drops an unsafe link there", () => {
    const html = '<b onclick="window.__cellPwned = true">hi</b><script>window.__cellPwned = true;</script>';
    render(
      <SafeAgentContent
        text={`| Note | Link | Picture |\n|---|---|---|\n| ${html} | [click me](javascript:alert(1)) | ![x](javascript:alert(1)) |`}
      />,
    );
    const table = screen.getByRole("table");
    expect(table.querySelector("b, script, [onclick], img")).toBeNull();
    expect(Array.from(table.querySelectorAll("a")).every((a) => !a.getAttribute("href"))).toBe(true);
    expect(rowsOf(table)[1]).toEqual([html, "click me", ""]);
    expect((window as unknown as { __cellPwned?: boolean }).__cellPwned).toBeUndefined();
  });

  it("keeps every word of a row with more cells than headings, in its last column", () => {
    // A bar the agent did not escape starts a new cell, in code and in a link too.
    render(
      <SafeAgentContent
        text={[
          "| Setting | Type | What it does |",
          "|---|---|---|",
          "| `column` | `str | None` | The column to read |",
          "",
          "| Source | Year |",
          "|---|---|",
          "| [Street Trees | NYC Open Data](https://example.com/trees) | 2015 |",
        ].join("\n")}
      />,
    );
    const [settings, sources] = screen.getAllByRole("table").map(rowsOf);
    expect(settings).toEqual([
      ["Setting", "Type", "What it does"],
      ["column", "`str", "None` | The column to read"],
    ]);
    expect(sources).toEqual([
      ["Source", "Year"],
      ["[Street Trees", "NYC Open Data](https://example.com/trees) | 2015"],
    ]);
  });

  it("draws a row with an empty cell too many, or a cell too few, as wide as its headings", () => {
    render(<SafeAgentContent text={"| Building | Floors |\n|---|---|\n| B-104 | 54 | |\n| B-087 |"} />);
    expect(rowsOf(screen.getByRole("table"))).toEqual([
      ["Building", "Floors"],
      ["B-104", "54"],
      ["B-087", ""],
    ]);
  });

  it("draws a table in a list and in a quote, and keeps every word there too", () => {
    const { container } = render(
      <SafeAgentContent
        text={[
          "1. The tallest:",
          "",
          "   | Building | Floors |",
          "   |---|---|",
          "   | B-104 | 54 | the tallest |",
          "",
          "> | Building | Floors |",
          "> |---|---|",
          "> | B-087 | 46 | by the park |",
        ].join("\n")}
      />,
    );
    const inList = within(container.querySelector("li") as HTMLElement).getByRole("table");
    expect(rowsOf(inList)).toEqual([
      ["Building", "Floors"],
      ["B-104", "54 | the tallest"],
    ]);
    const inQuote = within(container.querySelector("blockquote") as HTMLElement).getByRole("table");
    expect(rowsOf(inQuote)).toEqual([
      ["Building", "Floors"],
      ["B-087", "46 | by the park"],
    ]);
  });

  it("leaves lines with bars and no row of dashes as text", () => {
    const text = "| Building | Floors |\n| B-104 | 54 |";
    const { container } = render(<SafeAgentContent text={text} />);
    expect(screen.queryByRole("table")).toBeNull();
    expect(container.textContent).toBe(text);
  });

  it("draws a table cut short at each stage of its stream", () => {
    const complaints = jest.spyOn(console, "error");
    const { container, rerender } = render(<SafeAgentContent text="" />);
    const heading = "| Building | Floors |";
    // The headings alone, then part of the row of dashes: text until it is whole.
    for (const cut of [heading, `${heading}\n|`, `${heading}\n|--`, `${heading}\n|---|`]) {
      rerender(<SafeAgentContent text={cut} />);
      expect(screen.queryByRole("table")).toBeNull();
      expect(container.textContent).toBe(cut);
    }
    // Then its headings, half a row, and the row whole.
    for (const [cut, rows] of [
      ["", []],
      ["\n| B-1", [["B-1", ""]]],
      ["\n| B-104 | 5", [["B-104", "5"]]],
      ["\n| B-104 | 54 |", [["B-104", "54"]]],
    ] as [string, string[][]][]) {
      rerender(<SafeAgentContent text={`${heading}\n|---|---|${cut}`} />);
      expect(rowsOf(screen.getByRole("table"))).toEqual([["Building", "Floors"], ...rows]);
    }
    expect(complaints).not.toHaveBeenCalled();
    complaints.mockRestore();
  });

  it("keeps a table's box, its scroll and its focus as the reply grows", () => {
    const { rerender } = render(<SafeAgentContent text={TABLE} />);
    const box = screen.getByRole("group", { name: "Table" });
    box.focus();
    rerender(<SafeAgentContent text={`${TABLE} The next one is lower.`} />);
    // The same element: a new one would start again at the left, out of focus.
    expect(screen.getByRole("group", { name: "Table" })).toBe(box);
    expect(box).toHaveFocus();
    // And with one more row in the table itself.
    rerender(
      <SafeAgentContent text={TABLE.replace("\n\nBoth", "\n| B-231 | 164 | 2026-12-16 |\n\nBoth")} />,
    );
    expect(rowsOf(screen.getByRole("table"))).toHaveLength(4);
    expect(screen.getByRole("group", { name: "Table" })).toBe(box);
    expect(box).toHaveFocus();
  });

  it("adds tables and nothing else: an address, a ~ and a checkbox read as before", () => {
    // GitHub's Markdown would link the address, strike out what lies between
    // the ~ of the two ranges, and draw a checkbox.
    const words = "See https://example.com, ~100 m to ~200 m away: 100~200 m or 300~400 m.";
    const { container } = render(<SafeAgentContent text={`${words}\n\n- [ ] item`} />);
    expect(container.querySelector("a, del, input")).toBeNull();
    expect(container.querySelector("p")?.textContent).toBe(words);
    expect(container.querySelector("li")?.textContent).toBe("[ ] item");
  });
});

describe("SafeAgentContent code-block copy (memo dev/78)", () => {
  const writeText = jest.fn<Promise<void>, [string]>();
  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
  });

  it("fenced blocks get a Copy button; inline code gets none", () => {
    const { container } = render(
      <SafeAgentContent text={"Use `inline` here.\n\n```python\nprint('hi')\n```"} />,
    );
    expect(screen.getAllByRole("button", { name: "Copy code" })).toHaveLength(1);
    // The inline span is a bare <code> with no surrounding wrapper/button.
    const inline = Array.from(container.querySelectorAll("code")).find(
      (c) => c.textContent === "inline",
    );
    expect(inline?.closest("pre")).toBeNull();
  });

  it("copies the code content only — fences and language tag excluded", async () => {
    render(<SafeAgentContent text={"```python\nprint('hi')\nprint('bye')\n```"} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
    await act(async () => {});
    expect(writeText).toHaveBeenCalledWith("print('hi')\nprint('bye')");
  });

  it("hostile fence copies the literal text and still renders no script (REQ-SEC-002)", async () => {
    const { container } = render(
      <SafeAgentContent text={'```html\n<script>alert(1)</script>\n```'} />,
    );
    expect(container.querySelector("script")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
    await act(async () => {});
    expect(writeText).toHaveBeenCalledWith("<script>alert(1)</script>");
    expect(container.querySelector("script")).toBeNull();
  });
});

describe("AgentChatCard (docs/03 visual contract, generic shell)", () => {
  const card = {
    type: "card" as const,
    kind: "result",
    title: "Created dataset node",
    lines: ["noaa.parquet → DATA palette", "Provenance: agent-created"],
  };

  it("renders title and lines as plain text, its kind in its accessible name", () => {
    render(<AgentChatCard card={card} />);
    expect(screen.getByText("Created dataset node")).toBeInTheDocument();
    // Its title says what it is: no chip names its kind, which names the card.
    expect(screen.getByRole("group", { name: "result card: Created dataset node" })).toBeInTheDocument();
    expect(screen.queryByText("result")).toBeNull();
    expect(screen.getByText("noaa.parquet → DATA palette")).toBeInTheDocument();
  });

  it("card fields never render as markup", () => {
    const hostile = {
      type: "card" as const,
      kind: "result",
      title: "<b>bold?</b>",
      lines: ['<script>window.__cardPwned = true;</script>'],
    };
    const { container } = render(<AgentChatCard card={hostile} />);
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain("<b>bold?</b>");
  });

  it("unknown kinds render the same generic shell", () => {
    render(<AgentChatCard card={{ ...card, kind: "preview" }} />);
    expect(screen.getByRole("group", { name: "preview card: Created dataset node" })).toBeInTheDocument();
    expect(screen.getByText("Created dataset node")).toBeInTheDocument();
    expect(screen.getByText("noaa.parquet → DATA palette")).toBeInTheDocument();
  });

  it("carries no action buttons (docs/08 invariant)", () => {
    const { container } = render(<AgentChatCard card={card} />);
    expect(container.querySelector("button")).toBeNull();
  });
});
