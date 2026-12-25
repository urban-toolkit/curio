import React from "react";
import { Navigate } from "react-router-dom";
import { AuthFormWrapper } from "../../components/AuthForm/AuthFormWrapper";
import { SignUpForm } from "../../components/AuthForm/SignUpForm";
import { useGuestCopy } from "../../hook/useGuestCopy";
import { useUserContext } from "../../providers/UserProvider";

const SignUp: React.FC = () => {
  const { user, loading, enableUserAuth, skipProjectPage } = useUserContext();
  const entryRoute = skipProjectPage ? "/dataflow" : "/projects";
  // A guest whose work comes along creates an account here, and the form then
  // opens that work: the page sends no one to the gallery meanwhile.
  const { copy } = useGuestCopy();

  if (!loading && ((user && !copy) || !enableUserAuth)) {
    return <Navigate to={entryRoute} replace />;
  }

  return (
    <AuthFormWrapper>
      <SignUpForm />
    </AuthFormWrapper>
  );
};

export default SignUp;
