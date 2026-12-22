import React from "react";
import CSS from "csstype";
import { AuthFormHeading } from "../AuthForm/AuthFormHeading";
import { AuthFormWrapper } from "../AuthForm/AuthFormWrapper";

/** What a Curio without accounts shows a page it did not sign in: the server's
 * *words*, which say why and what to do. */
export const SignInRefused: React.FC<{ words: string }> = ({ words }) => (
  <AuthFormWrapper>
    <div style={containerStyle} role="alert">
      <AuthFormHeading title="Curio did not sign you in" subtitle={words} />
    </div>
  </AuthFormWrapper>
);

// The words name the page's address, which can be longer than a line.
const containerStyle: CSS.Properties = {
  width: "100%",
  maxWidth: "400px",
  overflowWrap: "anywhere",
};
