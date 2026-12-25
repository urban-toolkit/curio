import React from "react";
import CSS from "csstype";

/** What comes along to the account a hosted guest creates, or signs in to,
 *  from the message on one of Curio's dataflows (`utils/guestCopy.ts`). */
export const GuestCopyNote: React.FC<{ name: string }> = ({ name }) => (
  <p style={noteStyle} data-testid="guest-copy-note">
    Curio then copies <strong style={nameStyle}>{name}</strong> to your account, with your changes and their results.
  </p>
);

/** The colors of the canvas's message (UpMenu.module.css `.sharedBanner`). */
const noteStyle: CSS.Properties = {
  margin: 0,
  padding: "10px 13px",
  border: "1px solid #E6CD7A",
  borderRadius: "6px",
  backgroundColor: "#FFF4D6",
  color: "#7A5A00",
  fontSize: "13px",
  lineHeight: "19px",
};

const nameStyle: CSS.Properties = {
  fontWeight: 600,
};
