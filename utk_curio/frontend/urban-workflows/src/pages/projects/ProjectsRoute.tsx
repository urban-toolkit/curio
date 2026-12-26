import React, { useEffect } from "react";

import { useUserContext } from "../../providers/UserProvider";
import { whenIdle } from "../../utils/whenIdle";
import { Redirect, loadAhead } from "../pageParts";
import ProjectsList from "./ProjectsList";

const ProjectsRoute: React.FC = () => {
  const { skipProjectPage } = useUserContext();

  // A dataflow opens from here, so the canvas's part, with the code editor
  // that follows it, loads ahead of it.
  useEffect(() => whenIdle(() => void loadAhead("/dataflow")), []);

  if (skipProjectPage) return <Redirect to="/dataflow" />;

  return <ProjectsList />;
};

export default ProjectsRoute;
