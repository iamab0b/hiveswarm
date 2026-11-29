import React from "react";
import ReactDOM from "react-dom/client";
import { createBrowserRouter, Navigate, RouterProvider, useParams } from "react-router-dom";
import "./index.css";
import { Shell } from "./components/Shell";
import TerminalsPage from "./pages/Terminals";
import ControlPage from "./pages/Control";
import { IssuePage, IssuesPage, MyIssuesPage, TriagePage, ViewPage, WorkLayout } from "./pages/Work";
import { InboxPage } from "./components/work/Inbox";
import { ReviewsPage } from "./components/work/Reviews";
import { GoalPage, GoalsPage } from "./components/work/Goals";
import { WavePage, WavesPage } from "./components/work/Waves";
import { PageEditor, PagesPage } from "./components/work/Pages";
import { useStore } from "./lib/store";
import { HOME } from "./lib/utils";

/** Old addresses of a task or a session: open its record over the workspace it belongs to. */
function TaskRedirect() {
  const { id = "" } = useParams();
  const t = useStore((s) => s.taskById[id]);
  const boot = useStore((s) => s.bootstrapped);
  const openDetail = useStore((s) => s.openDetail);
  React.useEffect(() => { if (t) openDetail(t.id); }, [t, openDetail]);
  if (!boot) return <div className="p-6 text-[12px] text-dim">loading</div>;
  if (!t) return <Navigate to="/control" replace />;
  return <Navigate to={t.project === HOME ? "/" : `/p/${t.project}`} replace />;
}

function LeadRedirect() {
  const { project } = useParams();
  return <Navigate to={project ? `/p/${project}` : "/control"} replace />;
}

// Home and a project's workspace are the same page element on purpose: when the Home chat starts a project and the
// address changes, the page (and the chat's terminal in it) stays mounted.
const terminals = <TerminalsPage />;

const router = createBrowserRouter([
  {
    path: "/",
    element: <Shell />,
    children: [
      { index: true, element: terminals },
      { path: "p/:project", element: terminals },
      { path: "control", element: <ControlPage /> },
      {
        path: "work",
        element: <WorkLayout />,
        children: [
          { index: true, element: <Navigate to="/work/inbox" replace /> },
          { path: "inbox", element: <InboxPage /> },
          { path: "my", element: <MyIssuesPage /> },
          { path: "reviews", element: <ReviewsPage /> },
          { path: "all", element: <IssuesPage /> },
          { path: "p/:project", element: <IssuesPage /> },
          { path: "p/:project/issues", element: <IssuesPage /> },
          { path: "p/:project/triage", element: <TriagePage /> },
          { path: "p/:project/goals", element: <GoalsPage /> },
          { path: "p/:project/waves", element: <WavesPage /> },
          { path: "p/:project/pages", element: <PagesPage /> },
          { path: "goals/:id", element: <GoalPage /> },
          { path: "waves/:id", element: <WavePage /> },
          { path: "pages/:id", element: <PageEditor /> },
          { path: "views/:id", element: <ViewPage /> },
          { path: "issue/:key", element: <IssuePage /> },
        ],
      },
      { path: "lead", element: <LeadRedirect /> },
      { path: "lead/:project", element: <LeadRedirect /> },
      { path: "tasks/:id", element: <TaskRedirect /> },
      { path: "sessions/:id", element: <TaskRedirect /> },
      { path: "t/:id", element: <TaskRedirect /> },
      { path: "*", element: <Navigate to="/control" replace /> },
    ],
  },
]);

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <RouterProvider router={router} />
  </React.StrictMode>,
);
