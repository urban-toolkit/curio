import React from "react";
import { AuthFormWrapper } from "../../components/AuthForm/AuthFormWrapper";
import { SignUpForm } from "../../components/AuthForm/SignUpForm";
import { useGuestCopy } from "../../hook/useGuestCopy";
import { useUserContext } from "../../providers/UserProvider";
import { Redirect } from "../pageParts";

const SignUp: React.FC = () => {
  const { user, loading, enableUserAuth, skipProjectPage } = useUserContext();
  const entryRoute = skipProjectPage ? "/dataflow" : "/projects";
  // A guest whose work comes along creates an account here, and the form then
  // opens that work: the page sends no one to the gallery meanwhile.
  const { copy } = useGuestCopy();

  if (!loading && ((user && !copy) || !enableUserAuth)) {
    return <Redirect to={entryRoute} />;
  }

  return (
    <AuthFormWrapper>
      <SignUpForm />
    </AuthFormWrapper>
  );
};

export default SignUp;
