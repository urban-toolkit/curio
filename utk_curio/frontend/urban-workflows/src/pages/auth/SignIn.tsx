import React from "react";
import { Navigate } from "react-router-dom";
import { AuthFormWrapper } from "../../components/AuthForm/AuthFormWrapper";
import { SignInForm } from "../../components/AuthForm/SignInForm";
import { useGuestCopy } from "../../hook/useGuestCopy";
import { useUserContext } from "../../providers/UserProvider";

const SignIn: React.FC = () => {
  const { user, loading, enableUserAuth, skipProjectPage } = useUserContext();
  const entryRoute = skipProjectPage ? "/dataflow" : "/projects";
  // A guest whose work comes along signs in here, as on the sign-up page.
  const { copy } = useGuestCopy();

  if (!loading && ((user && !copy) || !enableUserAuth)) {
    return <Navigate to={entryRoute} replace />;
  }

  return (
    <AuthFormWrapper>
      <SignInForm />
    </AuthFormWrapper>
  );
};

export default SignIn;
