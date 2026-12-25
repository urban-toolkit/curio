import React from "react";

export interface PaletteRowMetaProps
  extends Omit<React.HTMLAttributes<HTMLDivElement>, "role" | "tabIndex" | "onClick" | "onKeyDown"> {
  /** A click on it, or Enter or Space with the focus on it. */
  onPress?: (event: React.SyntheticEvent) => void;
}

/**
 * What a palette's row says beside its icon, which is a button of its own: a
 * dataset's selects the nodes that use it. It is no `<button>`, since the whole
 * row drags, and Firefox starts no drag from the padding of a `<button>`.
 */
export const PaletteRowMeta: React.FC<PaletteRowMetaProps> = ({ onPress, children, ...rest }) => (
  <div
    {...rest}
    role="button"
    tabIndex={0}
    onClick={onPress}
    onKeyDown={(event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      onPress?.(event);
    }}
  >
    {children}
  </div>
);
