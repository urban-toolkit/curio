import React, { useState } from "react";

import { skillPicturePath, type SkillPicture } from "../../../services/agents";
import { useAuthedObjectUrl } from "../../../utils/useAuthedObjectUrl";
import styles from "./SkillPictureCard.module.css";

/** The narrowest a wider picture is drawn, in pixels, so its words can be read. */
const NARROWEST = 640;

/**
 * One of a skill's pictures in its details, on a card of its own: the picture,
 * as wide as the card and never wider than it is, then its caption, which is
 * its alt text too. Its box has the picture's shape before the picture
 * arrives, so nothing below it moves when it does. In a window too narrow for
 * it the box scrolls sideways, and it is a tab stop, as a table's in a reply
 * is (`AgentTable`).
 */
export const SkillPictureCard: React.FC<{ skill: string; picture: SkillPicture }> = ({ skill, picture }) => {
  const { path, caption, width, height } = picture;
  const { url, failed } = useAuthedObjectUrl(skillPicturePath(skill, path));
  // It arrived, and the browser cannot draw it.
  const [undrawn, setUndrawn] = useState(false);
  return (
    <figure className={styles.card} data-curio-skill-picture={path}>
      {failed || undrawn ? (
        <p className={styles.failed}>This picture could not be loaded.</p>
      ) : (
        <div className={styles.scroll} role="group" aria-label="Picture" tabIndex={0}>
          <div
            className={styles.box}
            style={{ aspectRatio: `${width} / ${height}`, maxWidth: width, minWidth: Math.min(width, NARROWEST) }}
          >
            {url ? <img className={styles.image} src={url} alt={caption} onError={() => setUndrawn(true)} /> : null}
          </div>
        </div>
      )}
      <figcaption className={styles.caption}>{caption}</figcaption>
    </figure>
  );
};
