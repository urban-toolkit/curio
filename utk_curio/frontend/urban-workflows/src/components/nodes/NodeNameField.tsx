import React, { useCallback, useRef, useState } from "react";
import { useSized } from "../../providers/flow/canvasLevel";

/**
 * The field a node's name turns into while it is renamed, wherever the name
 * stands: in its header, on its chip or in its summary. Enter keeps what is
 * typed, as leaving the field does, and Escape leaves the name as it was.
 */
export function NodeNameField({
  name,
  className,
  onRename,
  onClose,
}: {
  name: string;
  className: string;
  onRename: (name: string) => void;
  /** The field closes: its name was kept, or left as it was. */
  onClose: () => void;
}) {
  const [draft, setDraft] = useState(name);
  const field = useRef<HTMLInputElement>(null);
  useSized(field);
  const keep = useCallback(() => {
    const next = draft.trim();
    if (next && next !== name) onRename(next);
    onClose();
  }, [draft, name, onRename, onClose]);

  return (
    <input
      ref={field}
      className={`nodrag nowheel ${className}`}
      value={draft}
      aria-label="Node title"
      autoFocus
      onFocus={(e) => e.target.select()}
      // A press in the field is no press on the node, which opens a chip.
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={keep}
      onKeyDown={(e) => {
        if (e.key !== "Enter" && e.key !== "Escape") return;
        e.preventDefault();
        if (e.key === "Enter") keep();
        else onClose();
      }}
    />
  );
}
