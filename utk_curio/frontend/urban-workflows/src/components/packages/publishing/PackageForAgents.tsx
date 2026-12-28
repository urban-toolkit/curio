import React, { useState } from "react";

import { skillsApi, type SkillCard } from "../../../services/agents";
import { forAgentsRows, whoHoldsForAgents, type PackagePayload } from "../../../services/packages";
import { SkillDetailModal } from "../../skills/catalog/SkillDetailModal";
import sectionStyles from "../../agents/catalog/AgentDetailModal.module.css";
import reviewStyles from "./InstallPermissionsDialog.module.css";
import styles from "./PackageForAgents.module.css";

/**
 * A package's details, "For agents": what it gives Curio's agents, a row a
 * tool then a row a skill, each with what it does and whether it reads,
 * changes or is a skill, and under them who holds them. Nothing for a package
 * with neither.
 *
 * A skill's name opens the skill's details, the Skill Catalog's, over the
 * package's, as an agent's skills do (`AgentSkillsSection`): its card is read
 * by its name when it is clicked. A card of another package's or of Curio's,
 * which runs hold by that name, is not this one's.
 */
export const PackageForAgents: React.FC<{ pkg: PackagePayload }> = ({ pkg }) => {
  const [detail, setDetail] = useState<SkillCard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const rows = forAgentsRows(pkg);
  if (rows.length === 0) return null;

  const openSkill = async (name: string) => {
    setError(null);
    const unavailable = `The details of ${name} are not available.`;
    try {
      const card = await skillsApi.card(name);
      if (card?.package?.id.split("@")[0] === pkg.packageId) setDetail(card);
      else setError(unavailable);
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : unavailable);
    }
  };

  return (
    <section className={sectionStyles.section} data-curio-for-agents="true">
      <h3 className={sectionStyles.sectionLabel}>For agents ({rows.length})</h3>
      {error ? (
        <p className={sectionStyles.skillError} role="alert">
          {error}
        </p>
      ) : null}
      <ul className={styles.rows}>
        {rows.map((row) => (
          <li key={`${row.chip}:${row.id}`} className={styles.row}>
            <span className={styles.name}>
              {row.chip === "Skill" ? (
                <button
                  type="button"
                  className={`${sectionStyles.skillName} ${sectionStyles.skillNameButton}`}
                  data-curio-code="true"
                  aria-haspopup="dialog"
                  onClick={() => void openSkill(row.name)}
                >
                  {row.name}
                </button>
              ) : (
                row.name
              )}
            </span>
            <span className={styles.text}>{row.description}</span>
            <span className={styles.chip}>{row.chip}</span>
          </li>
        ))}
      </ul>
      <p className={styles.note}>{whoHoldsForAgents(rows)}</p>
      {detail ? <SkillDetailModal skill={detail} onClose={() => setDetail(null)} /> : null}
    </section>
  );
};

/** The same rows in short, in the review before the package is added: each
 *  name with its chip, and under them where a package's tools run. */
export const ForAgentsInReview: React.FC<{ pkg: PackagePayload }> = ({ pkg }) => {
  const rows = forAgentsRows(pkg);
  if (rows.length === 0) return null;
  return (
    <div className={styles.review} data-curio-for-agents="true">
      <p className={reviewStyles.depsTitle}>For agents</p>
      <ul className={styles.reviewRows}>
        {rows.map((row) => (
          <li key={`${row.chip}:${row.id}`} className={styles.reviewRow}>
            {row.chip === "Skill" ? (
              <span className={styles.reviewSkill} data-curio-code="true">{row.name}</span>
            ) : (
              <span className={styles.reviewName}>{row.name}</span>
            )}
            <span className={styles.chip}>{row.chip}</span>
          </li>
        ))}
      </ul>
      {rows.some((row) => row.chip !== "Skill") ? (
        <p className={styles.reviewNote}>
          The tools run on this Curio&apos;s server, as the package&apos;s nodes do, and get none of your keys.
        </p>
      ) : null}
    </div>
  );
};
