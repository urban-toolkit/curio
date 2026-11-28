import "./styles/fonts.css";
import "./styles/curioTokens.css";
import "./styles/base.css";
import React from "react";
import ReactDOM from "react-dom/client";
import * as monaco from "monaco-editor";
import { loader } from "@monaco-editor/react";
import { ThemeProvider } from "@mui/material/styles";
import { curioMuiTheme } from "./styles/muiTheme";
import { remeasureWhenTheCodeFontLoads } from "./styles/fontTokens";
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
  useParams,
} from "react-router-dom";

(self as any).MonacoEnvironment = {
  getWorker(_: string, label: string) {
    if (label === "json") {
      return new Worker(
        new URL("monaco-editor/esm/vs/language/json/json.worker", import.meta.url)
      );
    }
    if (label === "css" || label === "scss" || label === "less") {
      return new Worker(
        new URL("monaco-editor/esm/vs/language/css/css.worker", import.meta.url)
      );
    }
    if (label === "html" || label === "handlebars" || label === "razor") {
      return new Worker(
        new URL("monaco-editor/esm/vs/language/html/html.worker", import.meta.url)
      );
    }
    if (label === "typescript" || label === "javascript") {
      return new Worker(
        new URL("monaco-editor/esm/vs/language/typescript/ts.worker", import.meta.url)
      );
    }
    return new Worker(
      new URL("monaco-editor/esm/vs/editor/editor.worker", import.meta.url)
    );
  },
};

loader.config({ monaco });
(window as unknown as { monaco: typeof monaco }).monaco = monaco;
// The before-run of the remeasure: the code font loads as the page starts, and Monaco is not told.
remeasureWhenTheCodeFontLoads(() => undefined);

import "./registry";
import { refreshPackageRegistry } from "./registry/packageRegistryBootstrap";

/** Re-export for embedders / tooling that imports the app entry-point. */
export { refreshPackageRegistry };

(window as unknown as { curio?: Record<string, unknown> }).curio = {
  ...((window as unknown as { curio?: Record<string, unknown> }).curio ?? {}),
  refreshPackageRegistry,
};

// Boot sequence:
//   Fetch installed packages first — `refreshPackageRegistry()` registers every
//   package-derived descriptor (including the auto-installed `curio.builtin@1`)
//   so the palette is populated before anything reads it.
//
//   An anonymous boot is a genuine no-op: `refreshPackageRegistry` returns
//   early without a session token, because `/api/packages` requires auth and
//   would only 401 on the sign-up page. Sign-in refreshes the registry itself.
void refreshPackageRegistry();

import UserProvider, { useUserContext } from "./providers/UserProvider";
import { ToastProvider } from "./providers/ToastProvider";
import { listenForPeerDatasetCatalogRefresh } from "./services/datasetCatalog";
import { BackendHealthBanner } from "./providers/BackendHealthBanner";
import { MainCanvas } from "./components/MainCanvas";
import { ReactFlowProvider } from "reactflow";
import ProvenanceProvider from "./providers/ProvenanceProvider";
import { RequireAuth } from "./components/RequireAuth";
import ErrorBoundary from "./components/ErrorBoundary";
import { DatasetDetailsProvider } from "./components/datasets/catalog/DatasetDetailsProvider";
import { TooltipLayer } from "./components/tooltip/TooltipLayer";

import SignIn from "./pages/auth/SignIn";
import SignUp from "./pages/auth/SignUp";
import ProjectsList from "./pages/projects/ProjectsList";
import CatalogMasterPage from "./pages/catalog/CatalogMasterPage";
import NodeCatalogBrowse from "./pages/catalog/NodeCatalogBrowse";
import DataCatalogBrowse from "./pages/dataCatalog/DataCatalogBrowse";
import AgentCatalogBrowse from "./pages/agents/AgentCatalogBrowse";
import SkillCatalogBrowse from "./pages/skills/SkillCatalogBrowse";
import DiscoveryCatalogBrowse from "./pages/discovery/DiscoveryCatalogBrowse";
import DiscoverySourceDetail from "./pages/discovery/DiscoverySourceDetail";
import ModelCatalogBrowse from "./pages/models/ModelCatalogBrowse";
import ScenarioCatalogBrowse from "./pages/scenarios/ScenarioCatalogBrowse";
import { DataflowProviders } from "./components/DataflowProviders";
import DashboardPage from "./pages/dashboard/DashboardPage";
import { SHARE_UUID_RE } from "./utils/shareLinks";
import { basePath } from "./utils/basePath";
import { backendUrl } from "./utils/backendUrl";
import MonitorPage from "./pages/monitor/MonitorPage";
import SettingsPage from "./pages/settings/SettingsPage";
import { installClientErrorReporter } from "./utils/clientErrorReporter";

const MainCanvasRoute: React.FC = () => (
  <DataflowProviders>
    <MainCanvas />
  </DataflowProviders>
);

/**
 * A dataflow's dashboard: the same project, the same id, rendered as a page.
 *
 * Only a real project id reaches the page. ``/dashboard/new`` would otherwise
 * take ProjectLoader's unsaved-dataflow branch and render a blank canvas with a
 * dashboard's chrome, which is a state nothing can act on.
 */
const DashboardRoute: React.FC = () => {
  const { id } = useParams<{ id?: string }>();

  if (!id || !SHARE_UUID_RE.test(id)) return <Navigate to="/projects" replace />;

  return (
    <DataflowProviders presentation>
      <DashboardPage />
    </DataflowProviders>
  );
};

const LegacyWorkflowRedirect: React.FC = () => {
  const { id } = useParams<{ id?: string }>();

  return <Navigate to={id ? `/dataflow/${id}` : "/dataflow"} replace />;
};

const HomeRedirect: React.FC = () => {
  const { skipProjectPage } = useUserContext();

  return <Navigate to={skipProjectPage ? "/dataflow" : "/projects"} replace />;
};

const ProjectsRoute: React.FC = () => {
  const { skipProjectPage } = useUserContext();

  if (skipProjectPage) return <Navigate to="/dataflow" replace />;

  return <ProjectsList />;
};

const App: React.FC = () => {
  return (
    <BrowserRouter basename={basePath() || undefined}>
      <BackendHealthBanner>
        <ToastProvider>
            <ReactFlowProvider>
                <ProvenanceProvider>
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
                    <Routes>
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
                      <Route index element={<Navigate to="nodes" replace />} />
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
                      element={
                        <RequireAuth>
                          <HomeRedirect />
                        </RequireAuth>
                      }
                    />
                    </Routes>
                    </DatasetDetailsProvider>
                    </ErrorBoundary>
                  </UserProvider>
                </ProvenanceProvider>
            </ReactFlowProvider>
        </ToastProvider>
      </BackendHealthBanner>
    </BrowserRouter>
  );
};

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
