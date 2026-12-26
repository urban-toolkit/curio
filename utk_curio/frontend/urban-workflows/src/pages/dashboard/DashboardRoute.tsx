/**
 * A dataflow's dashboard: the same project, the same id, rendered as a page.
 *
 * Only a real project id reaches the page. ``/dashboard/new`` would otherwise
 * take ProjectLoader's unsaved-dataflow branch and render a blank canvas with a
 * dashboard's chrome, which is a state nothing can act on.
 */
import "../../registry/nodeSystem";
import React from "react";
import { useParams } from "react-router-dom";

import { DataflowProviders } from "../../components/DataflowProviders";
import { SHARE_UUID_RE } from "../../utils/shareLinks";
import { Redirect } from "../pageParts";
import DashboardPage from "./DashboardPage";

const DashboardRoute: React.FC = () => {
  const { id } = useParams<{ id?: string }>();

  if (!id || !SHARE_UUID_RE.test(id)) return <Redirect to="/projects" />;

  return (
    <DataflowProviders presentation>
      <DashboardPage />
    </DataflowProviders>
  );
};

export default DashboardRoute;
