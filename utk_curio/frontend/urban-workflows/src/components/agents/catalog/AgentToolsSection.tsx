import React, { useState } from "react";

import type { AgentCard, AgentTool } from "../../../services/agents";
import { packagesApi, type PackagePayload } from "../../../services/packages";
import { PackageDetailModal } from "../../packages/publishing/PackageDetailModal";
import styles from "./AgentDetailModal.module.css";

/** What the packages of its dataflow add to an agent's tools, by what the
 *  agent holds of them (`AgentCard.packageTools`). */
const FROM_PACKAGES: Record<"all" | "reads", string> = {
  all: "On a dataflow that uses a package, also that package's tools.",
  reads: "On a dataflow that uses a package, also that package's tools that read.",
};

/**
 * An agent's tools, the second of the docs' words in its details
 * (docs/AGENT-CATALOG.md, "Tools"): what it uses in its chat, by the name each
 * has for people, and under them what its dataflow's packages add.
 *
 * A tool of a package the agent's manifest names says which package, whose
 * name opens that package's details over the agent's: its row is read from the
 * Node Catalog when it is clicked. The two windows stack (`ModalShell`), so
 * Escape closes the package's and leaves the agent's.
 */
export const AgentToolsSection: React.FC<{ agent: Pick<AgentCard, "tools" | "packageTools"> }> = ({ agent }) => {
  const [detail, setDetail] = useState<PackagePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Every listing sends these; a card built anywhere else may not.
  const tools = agent.tools ?? [];
  const more = agent.packageTools ? FROM_PACKAGES[agent.packageTools] : null;

  const openPackage = async ({ dirName, name }: NonNullable<AgentTool["package"]>) => {
    setError(null);
    const unavailable = `The details of ${name} are not available.`;
    try {
      const { packages } = await packagesApi.catalog();
      const found = packages.find((pkg) => pkg.dirName === dirName);
      if (found) setDetail(found);
      else setError(unavailable);
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : unavailable);
    }
  };

  return (
    <section className={styles.section}>
      <h3 className={styles.sectionLabel}>Tools</h3>
      {error ? (
        <p className={styles.skillError} role="alert">
          {error}
        </p>
      ) : null}
      {tools.length > 0 ? (
        <ul className={styles.list}>
          {tools.map((tool) => {
            const from = tool.package;
            return (
              <li key={tool.id}>
                {tool.label}
                {from ? (
                  <span className={styles.toolFrom}>
                    {" from "}
                    <button
                      type="button"
                      className={styles.toolPackage}
                      aria-haspopup="dialog"
                      onClick={() => void openPackage(from)}
                    >
                      {from.name}
                    </button>
                  </span>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className={styles.sectionText}>None</p>
      )}
      {more ? <p className={styles.toolsNote}>{more}</p> : null}
      {detail ? <PackageDetailModal pkg={detail} isPublished onClose={() => setDetail(null)} /> : null}
    </section>
  );
};

export default AgentToolsSection;
