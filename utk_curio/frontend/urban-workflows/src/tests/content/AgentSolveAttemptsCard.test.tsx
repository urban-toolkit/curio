/**
 * dev/127: the owner's requirement, tested — "it is important to clearly
 * display all attempts to fix in the chat transcript", with "the code it
 * attempted to execute alongside the error message".
 */
import fs from "fs";
import path from "path";
import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import "@testing-library/jest-dom";
import {
  AgentSolveAttemptsCard,
  stoppedByPhrase,
} from "../../components/agents/content/AgentSolveAttemptsCard";
import type { AgentSolveAttemptsPart } from "../../services/agents";

/** The table the server's failure sentences read too. */
const sharedStopReasons = () => {
  const { phrases } = require("../../contracts/solveStopReasons.json") as {
    phrases: Readonly<Record<string, string>>;
  };
  return { STOP_REASONS: Object.keys(phrases), STOPPED_BY_PHRASES: phrases };
};

const part = (over: Partial<AgentSolveAttemptsPart> = {}): AgentSolveAttemptsPart => ({
  type: "solveAttempts",
  nodeId: "08b108a1",
  label: "Calculate Density — Join population data to boundaries",
  attachmentId: "att-nb",
  rounds: 3,
  stoppedBy: "rounds",
  verdict: "fail",
  attempts: [
    {
      round: 1,
      verdict: "fail",
      kind: "execution-error",
      error: "KeyError: 'community_area' · at .../pandas/core/generic.py:1776 in _get_label_or_level_values",
      code: "boundaries = input_0\npopulation = input_1\nmerged = boundaries.merge(population, on='community_area')",
      durationMs: 4120,
    },
    {
      round: 2,
      verdict: "fail",
      kind: "execution-error",
      error:
        "KeyError: 'No common column found between boundaries and population datasets to perform a join.' · raised by the code's own check, not by the library",
      code: "raise KeyError('No common column found between boundaries and population datasets to perform a join.')",
      durationMs: 8677,
    },
    {
      round: 3,
      verdict: "fail",
      kind: "execution-error",
      error: "AttributeError: 'DataFrame' object has no attribute 'crs'",
      code: "merged = population.merge(boundaries, left_on='GEOID', right_on='area_numbe')\nreturn merged.to_crs(3395)",
      durationMs: 3110,
    },
  ],
  ...over,
});

describe("AgentSolveAttemptsCard (dev/127)", () => {
  it("shows every attempt, with its round, error and the code it ran", () => {
    render(<AgentSolveAttemptsCard part={part()} />);
    const card = screen.getByRole("group", {
      name: /Attempts to fix Calculate Density/,
    });
    // All three attempts, none summarized away.
    expect(within(card).getByText(/Round 1 · execution-error · 4.1 s/)).toBeInTheDocument();
    expect(within(card).getByText(/Round 2 · execution-error · 8.7 s/)).toBeInTheDocument();
    expect(within(card).getByText(/Round 3 · execution-error · 3.1 s/)).toBeInTheDocument();
    // The exception lines are whole — the report's were cut mid-token.
    expect(card).toHaveTextContent("KeyError: 'community_area'");
    expect(card).toHaveTextContent("AttributeError: 'DataFrame' object has no attribute 'crs'");
    expect(card).toHaveTextContent("raised by the code's own check");
    // And the code beside each of them.
    expect(card).toHaveTextContent("boundaries.merge(population, on='community_area')");
    expect(card).toHaveTextContent("left_on='GEOID', right_on='area_numbe'");
    expect(within(card).getAllByText("The code this attempt ran")).toHaveLength(3);
  });

  it("says a corrected chart's round its grammar validated was validated, with the document it checked, never why nothing ran", () => {
    render(
      <AgentSolveAttemptsCard
        part={part({
          label: "Density chart",
          stoppedBy: "not-executable",
          verdict: "not-executable",
          rounds: 2,
          attempts: [
            { round: 1, verdict: "fail", kind: "document-invalid", error: "the document's encoding.x needs a type", code: '{"mark": "bar"}' },
            {
              round: 2, verdict: "not-executable", kind: "not-executable", error: "", documentValidated: "vis-vega",
              code: '{"mark": "bar", "encoding": {"x": {"field": "a", "type": "quantitative"}}}',
            },
          ],
        })}
      />,
    );
    const card = screen.getByRole("group", { name: /Attempts to fix Density chart/ });
    expect(within(card).getByText("Round 2 · validated against its grammar")).toBeInTheDocument();
    expect(within(card).getByText("The document this round validated")).toBeInTheDocument();
    expect(within(card).getByText("2 attempts · the last one validated against its grammar")).toBeInTheDocument();
    expect(card).not.toHaveTextContent(/not-executable|cannot run|no code the sandbox could run/);
    // The round that failed keeps its error and the code it checked.
    expect(within(card).getByText(/Round 1 · document-invalid/)).toBeInTheDocument();
    expect(card).toHaveTextContent("the document's encoding.x needs a type");
    expect(within(card).getByText("The code this attempt ran")).toBeInTheDocument();
  });

  it("says of the code that corrects a run below a browser's work that it was not run, never that it ran", () => {
    const why = "only a browser makes what it reads, so its code was not run; Run the dataflow to see it";
    render(
      <AgentSolveAttemptsCard
        part={part({
          label: "Shares",
          stoppedBy: "browser-input",
          verdict: "not-executable",
          rounds: 2,
          attempts: [
            { round: 1, verdict: "fail", kind: "execution-error", error: "TypeError: list indices must be integers", code: 'input_0["sky"]' },
            { round: 2, verdict: "not-executable", kind: "not-executable", error: why, code: 'curio_layer(input_0, "sky")' },
          ],
        })}
      />,
    );
    const card = screen.getByRole("group", { name: /Attempts to fix Shares/ });
    expect(within(card).getByText("2 attempts · only a browser makes what it reads")).toBeInTheDocument();
    expect(within(card).getByText("What this attempt wrote, not run")).toBeInTheDocument();
    expect(within(card).getAllByText("The code this attempt ran")).toHaveLength(1);
  });

  it("names how many attempts there were and what stopped the loop", () => {
    render(<AgentSolveAttemptsCard part={part()} />);
    expect(screen.getByText(/3 attempts · the attempt cap was reached/)).toBeInTheDocument();
    expect(stoppedByPhrase("budget")).toBe("this node's time budget was spent");
    expect(stoppedByPhrase("nonsense")).toBe("");
  });

  it("says every stop in the words of the table the server reads", () => {
    const { STOP_REASONS, STOPPED_BY_PHRASES } = sharedStopReasons();
    expect(STOP_REASONS.length).toBeGreaterThan(0);
    expect(Object.keys(STOPPED_BY_PHRASES).sort()).toEqual([...STOP_REASONS].sort());
    for (const reason of STOP_REASONS) {
      expect(stoppedByPhrase(reason)).toBe(STOPPED_BY_PHRASES[reason]);
    }
  });

  it("names the session's time budget apart from the node's", () => {
    const { STOPPED_BY_PHRASES } = sharedStopReasons();
    expect(STOPPED_BY_PHRASES.session).toBe("this session's time budget was spent");
    expect(STOPPED_BY_PHRASES.budget).toBe("this node's time budget was spent");
    render(<AgentSolveAttemptsCard part={part({ stoppedBy: "session" })} />);
    expect(
      screen.getByText("3 attempts · this session's time budget was spent"),
    ).toBeInTheDocument();
  });

  it("keeps no stop words of its own", () => {
    const source = fs.readFileSync(
      path.resolve(__dirname, "../../components/agents/content/AgentSolveAttemptsCard.tsx"),
      "utf8",
    );
    expect(source).toContain('from "../../../contracts/solveStopReasons.json"');
    expect(source).not.toMatch(/time budget|attempt cap/);
  });

  it("opens the last attempt and leaves the earlier ones collapsed", () => {
    render(<AgentSolveAttemptsCard part={part()} />);
    const rows = document.querySelectorAll("details");
    expect(rows).toHaveLength(3);
    expect((rows[0] as HTMLDetailsElement).open).toBe(false);
    expect((rows[2] as HTMLDetailsElement).open).toBe(true);
  });

  it("opens the node's own agent, naming the node", () => {
    const onOpenChat = jest.fn();
    render(<AgentSolveAttemptsCard part={part()} onOpenChat={onOpenChat} agentName="Node Builder" />);
    const button = screen.getByRole("button", {
      name: /Open the Node Builder for Calculate Density/,
    });
    fireEvent.click(button);
    expect(onOpenChat).toHaveBeenCalledWith("att-nb");
  });

  it("renders no action without an attachment or a way to open it", () => {
    render(<AgentSolveAttemptsCard part={part({ attachmentId: null })} onOpenChat={jest.fn()} />);
    expect(screen.queryByRole("button", { name: /Open Node Builder/ })).toBeNull();
    render(<AgentSolveAttemptsCard part={part()} />);
    expect(screen.queryByRole("button", { name: /Open Node Builder/ })).toBeNull();
  });

  it("renders a decline as prose, never as runnable code", () => {
    render(
      <AgentSolveAttemptsCard
        part={part({
          stoppedBy: "decline",
          attempts: [
            {
              round: 1,
              verdict: "fail",
              kind: "source-missing",
              error: "the content builder declined: the Census API requires an API key",
              code: "I cannot write this without an API key for api.census.gov.",
              codeIsProse: true,
            },
          ],
        })}
      />,
    );
    expect(
      screen.getByText("What the builder said instead of writing code"),
    ).toBeInTheDocument();
    expect(document.querySelector("pre")).toBeNull();
    expect(screen.getByText(/the builder declined: it needs something from you/)).toBeInTheDocument();
  });

  it("names a one-line answer as a stop of its own and shows it as prose", () => {
    render(
      <AgentSolveAttemptsCard
        part={part({
          rounds: 1,
          stoppedBy: "answer",
          attempts: [
            {
              round: 1,
              verdict: "fail",
              kind: "one-line-answer",
              error: "the content builder answered: These inputs cannot be joined.",
              code: "These inputs cannot be joined.",
              codeIsProse: true,
            },
          ],
        })}
      />,
    );
    expect(screen.getByText("1 attempt · the builder answered instead of writing code")).toBeInTheDocument();
    expect(screen.getByText("What the builder said instead of writing code")).toBeInTheDocument();
    expect(document.querySelector("pre")).toBeNull();
  });

  it("says when a field or the trail itself was truncated", () => {
    render(
      <AgentSolveAttemptsCard
        part={part({
          elided: 4,
          attempts: [
            {
              round: 5,
              verdict: "fail",
              kind: "execution-error",
              error: "ValueError: boom",
              errorTruncated: true,
              code: "x = 1",
              codeTruncated: true,
            },
          ],
        })}
      />,
    );
    expect(screen.getByText(/The code this attempt ran \(truncated\)/)).toBeInTheDocument();
    expect(screen.getByText(/4 earlier attempts not shown/)).toBeInTheDocument();
  });

  it("survives an empty trail without inventing one", () => {
    render(<AgentSolveAttemptsCard part={part({ attempts: [], rounds: 0 })} />);
    expect(screen.getByText(/0 attempts/)).toBeInTheDocument();
    expect(document.querySelectorAll("details")).toHaveLength(0);
  });
});
