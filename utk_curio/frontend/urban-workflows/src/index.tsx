import "./styles/fonts.css";
import "./styles/curioTokens.css";
import "./styles/base.css";
// Every page's global sheets, here so that they come first and in one order: a
// page loads its own sheets with its own part, and of two rules as heavy as
// each other the one loaded last wins.
import "reactflow/dist/style.css";
import "./components/editing/widgets/widgetReferences.css";
import "./components/styles.css";
import "bootstrap/dist/css/bootstrap.min.css";
import "./components/editing/WidgetsEditor.css";
import "./components/editing/NodeEditor.css";
import "./components/Node.css";
import "./components/MainCanvas.css";
import React, { Suspense } from "react";
import ReactDOM from "react-dom/client";
import { ThemeProvider } from "@mui/material/styles";
import { curioMuiTheme } from "./styles/muiTheme";
import { loadTheCodeFont } from "./styles/fontTokens";
import {
  Route,
  createRoutesFromElements,
  matchRoutes,
  useParams,
  useRoutes,
} from "react-router-dom";

// As the page opens, before any text on it asks for the font.
loadTheCodeFont();

import "./registry/pageGlobals";
import { refreshPackageRegistry } from "./registry/packageRegistryBootstrap";

/** Re-export for embedders / tooling that imports the app entry-point. */
export { refreshPackageRegistry };

import UserProvider, { useUserContext } from "./providers/UserProvider";
import { ToastProvider } from "./providers/ToastProvider";
import { listenForPeerDatasetCatalogRefresh } from "./services/datasetCatalog/datasetCatalogApi";
import { BackendHealthBanner } from "./providers/BackendHealthBanner";
import { Loading } from "./components/login/Loading";
import { RequireAuth } from "./components/RequireAuth";
import ErrorBoundary from "./components/ErrorBoundary";
import { DatasetDetailsProvider } from "./components/datasets/catalog/DatasetDetailsProvider";
import { TooltipLayer } from "./components/tooltip/TooltipLayer";

import SignIn from "./pages/auth/SignIn";
import SignUp from "./pages/auth/SignUp";
import { Redirect, loadOpeningPage, pagePart, setPageRoutes } from "./pages/pageParts";
import { PageRouter } from "./standalone/PageRouter";
import { isStandaloneDashboard } from "./standalone/dashboardPayload";
import { getToken } from "./utils/authApi";
import { backendUrl } from "./utils/backendUrl";
import { basePath } from "./utils/basePath";
import { isShareLinkPath } from "./utils/shareLinks";
import { installClientErrorReporter } from "./utils/clientErrorReporter";

// The pages, each in a part of its own (pages/pageParts.tsx). What this file
// imports directly is the main script, which every page loads, sign-in
// included: no canvas, no kind of node, no chart (tests/bundling).
const ProjectsRoute = pagePart(() => import(/* webpackChunkName: "projects" */ "./pages/projects/ProjectsRoute"));
const MainCanvasRoute = pagePart(() => import(/* webpackChunkName: "canvas" */ "./pages/dataflow/CanvasRoute"));
const DashboardRoute = pagePart(() => import(/* webpackChunkName: "dashboard" */ "./pages/dashboard/DashboardRoute"));
const CatalogMasterPage = pagePart(() => import(/* webpackChunkName: "catalog" */ "./pages/catalog/CatalogMasterPage"));
const NodeCatalogBrowse = pagePart(() => import(/* webpackChunkName: "node-catalog" */ "./pages/catalog/NodeCatalogBrowse"));
const DataCatalogBrowse = pagePart(() => import(/* webpackChunkName: "data-catalog" */ "./pages/dataCatalog/DataCatalogBrowse"));
const AgentCatalogBrowse = pagePart(() => import(/* webpackChunkName: "agent-catalog" */ "./pages/agents/AgentCatalogBrowse"));
const SkillCatalogBrowse = pagePart(() => import(/* webpackChunkName: "skill-catalog" */ "./pages/skills/SkillCatalogBrowse"));
const DiscoveryCatalogBrowse = pagePart(() => import(/* webpackChunkName: "discovery-catalog" */ "./pages/discovery/DiscoveryCatalogBrowse"));
const DiscoverySourceDetail = pagePart(() => import(/* webpackChunkName: "discovery-source" */ "./pages/discovery/DiscoverySourceDetail"));
const ModelCatalogBrowse = pagePart(() => import(/* webpackChunkName: "model-catalog" */ "./pages/models/ModelCatalogBrowse"));
const ScenarioCatalogBrowse = pagePart(() => import(/* webpackChunkName: "scenario-catalog" */ "./pages/scenarios/ScenarioCatalogBrowse"));
const MonitorPage = pagePart(() => import(/* webpackChunkName: "monitor" */ "./pages/monitor/MonitorPage"));
const SettingsPage = pagePart(() => import(/* webpackChunkName: "settings" */ "./pages/settings/SettingsPage"));

const LegacyWorkflowRedirect: React.FC = () => {
  const { id } = useParams<{ id?: string }>();

  return <Redirect to={id ? `/dataflow/${id}` : "/dataflow"} />;
};

const HomeRedirect: React.FC = () => {
  const { skipProjectPage } = useUserContext();

  return <Redirect to={skipProjectPage ? "/dataflow" : "/projects"} />;
};

const ROUTES = createRoutesFromElements(
  <>
    <Route path="/auth/signin" element={<SignIn />} />
    <Route path="/auth/signup" element={<SignUp />} />
    <Route
      path="/projects"
      element={
        <RequireAuth>
          <ProjectsRoute />
        </RequireAuth>
      }
    />
    <Route
      path="/dataflow/:id?"
      element={
        <RequireAuth>
          <MainCanvasRoute />
        </RequireAuth>
      }
    />
    <Route
      path="/dashboard/:id"
      element={
        <RequireAuth>
          <DashboardRoute />
        </RequireAuth>
      }
    />
    <Route
      path="/catalog"
      element={
        <RequireAuth>
          <CatalogMasterPage />
        </RequireAuth>
      }
    >
      <Route index handle={{ leadsTo: "/catalog/nodes" }} element={<Redirect to="/catalog/nodes" />} />
      <Route path="nodes" element={<NodeCatalogBrowse />} />
      {/* One page for both: a dataset's link opens that
          dataset's details over the Data Catalog. */}
      <Route path="data/:datasetId?" element={<DataCatalogBrowse />} />
      <Route path="agents" element={<AgentCatalogBrowse />} />
      {/* A skill's details are a modal over the page, so the
          route takes no name. */}
      <Route path="skills" element={<SkillCatalogBrowse />} />
      <Route path="discovery" element={<DiscoveryCatalogBrowse />} />
      <Route
        path="discovery/:sourceDir"
        element={<DiscoverySourceDetail />}
      />
      {/* One page for both, as for datasets: a model's link
          opens that model's details over the Model Catalog. */}
      <Route path="models/:modelId?" element={<ModelCatalogBrowse />} />
      {/* A scenario's id is unique in its project only, so
          its link names both; it opens that scenario's
          details over the Scenario Catalog. */}
      <Route
        path="scenarios/:projectId?/:scenarioId?"
        element={<ScenarioCatalogBrowse />}
      />
    </Route>
    {/* Deliberately outside RequireAuth: the monitor is
        public, so whoever is hitting a problem can read it and
        share it without an account. /monitor is its Status
        tab, /monitor/usage its Usage tab. */}
    <Route path="/monitor/:tab?" element={<MonitorPage />} />
    {/* API Settings: /settings/keys and /settings/agents. */}
    <Route
      path="/settings/:tab?"
      element={
        <RequireAuth>
          <SettingsPage />
        </RequireAuth>
      }
    />
    <Route
      path="/workflow/:id?"
      element={<LegacyWorkflowRedirect />}
    />
    <Route
      path="/"
      handle={{ leadsTo: "/projects" }}
      element={
        <RequireAuth>
          <HomeRedirect />
        </RequireAuth>
      }
    />
  </>,
);
setPageRoutes(ROUTES);

const Pages: React.FC = () => useRoutes(ROUTES);

const App: React.FC = () => {
  return (
    <PageRouter>
      <BackendHealthBanner>
        <ToastProvider>
          <UserProvider>
            {/* Backstop under the per-node boundaries (#201): a throw
                from page chrome rather than from a node still has to
                land somewhere other than a blank document. */}
            <ErrorBoundary label="route">
              {/* The one tooltip every hover shows, on every page. */}
              <TooltipLayer />
              {/* The catalog pages' one dataset details modal; the canvas
                  mounts its own, with the dataflow behind it. */}
              <DatasetDetailsProvider closeOnNavigate>
                {/* The spinner the sign-in check shows, until the page the
                    app opened at is here. */}
                <Suspense fallback={<Loading />}>
                  <Pages />
                </Suspense>
              </DatasetDetailsProvider>
            </ErrorBoundary>
          </UserProvider>
        </ToastProvider>
      </BackendHealthBanner>
    </PageRouter>
  );
};

// The page the app opens at loads beside the sign-in check, not after it, but
// for one whose visitor that check may leave at the sign-in form.
const { pathname } = window.location;
const behindSignIn = (matchRoutes(ROUTES, pathname, basePath() || "/") ?? []).some(
  ({ route }) => React.isValidElement(route.element) && route.element.type === RequireAuth,
);
if (!behindSignIn || getToken() || isShareLinkPath(pathname) || isStandaloneDashboard()) void loadOpeningPage();

// A rejected promise nobody caught reaches `window` as an `unhandledrejection`,
// and webpack-dev-server's `client.overlay.runtimeErrors` listens for exactly
// that - so in development one escaped rejection paints the error overlay over
// the whole app (#201). Logging it here does not stop the overlay, but it names
// the rejection in the console instead of leaving only the overlay's stack, and
// it makes an escaped promise visible in production too, where there is no
// overlay at all and the failure was previously silent.
window.addEventListener("unhandledrejection", (event) => {
  console.error("[curio] unhandled promise rejection:", event.reason);
});

// Catalog mutations in ANOTHER tab must invalidate this one's cache. Without
// this the broadcast has no listener and the cross-tab half is inert: adding a
// dataset to all projects from `/catalog` in one tab left a dataflow open in
// another serving a listing cached from before the mutation.
listenForPeerDatasetCatalogRefresh();

// Installed before the first render so a crash during mount is reported too.
// The reporter caps itself and never throws; see clientErrorReporter.ts.
installClientErrorReporter();

// DuckDB's worker starts from a blob and cannot see this page; autk-db hands
// it this absolute address (webpack/autkDbDuckdbAssets.js).
(globalThis as any).__curioBackendUrl = new URL(backendUrl() || "/", window.location.href).href;

const root = ReactDOM.createRoot(document.getElementById("root")!);

root.render(
  <ThemeProvider theme={curioMuiTheme}>
    <App />
  </ThemeProvider>
);
