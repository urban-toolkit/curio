import React from "react";
import { useUserContext } from "../providers/UserProvider";
import { Loading } from "./login/Loading";
import { SignInRefused } from "./login/SignInRefused";
import SignIn from "../pages/auth/SignIn";

export const RequireAuth: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => {
  const { user, loading, enableUserAuth, signInRefusal } = useUserContext();

  if (loading) return <Loading />;
  if (!user) {
    if (signInRefusal) return <SignInRefused words={signInRefusal} />;
    if (!enableUserAuth) return <Loading />;
    return <SignIn />;
  }

  return <>{children}</>;
};
