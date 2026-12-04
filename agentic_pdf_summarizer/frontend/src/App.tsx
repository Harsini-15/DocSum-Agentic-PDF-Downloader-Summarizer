import { useEffect, useState } from "react";
import { api } from "./api";
import { Layout } from "./components/Layout";
import { EvaluationPage } from "./pages/EvaluationPage";
import { HomePage } from "./pages/HomePage";
import { ResultsPage } from "./pages/ResultsPage";
import { WorkflowPage } from "./pages/WorkflowPage";
import type { HealthResponse, PageKey } from "./types";

export function App() {
  const [activePage, setActivePage] = useState<PageKey>("submit");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [refreshSignal, setRefreshSignal] = useState(0);

  const loadHealth = async () => {
    try {
      const res = await api.getHealth();
      setHealth(res);
    } catch {
      setHealth(null);
    }
  };

  useEffect(() => {
    void loadHealth();
  }, [refreshSignal]);

  const handleWorkflowStarted = (runId: string) => {
    setActiveRunId(runId);
    setActivePage("workflow");
  };

  const handleRunCompleted = () => {
    setRefreshSignal((n) => n + 1);
  };

  return (
    <Layout activePage={activePage} onNavigate={setActivePage}>
      {activePage === "submit" && (
        <HomePage
          health={health}
          onWorkflowStarted={handleWorkflowStarted}
        />
      )}
      {activePage === "workflow" && (
        <WorkflowPage
          activeRunId={activeRunId}
          onSelectRun={(id) => setActiveRunId(id)}
          onNavigate={setActivePage}
          onRunCompleted={handleRunCompleted}
        />
      )}
      {activePage === "results" && (
        <ResultsPage
          activeRunId={activeRunId}
          refreshSignal={refreshSignal}
          onNavigate={setActivePage}
        />
      )}
      {activePage === "evaluation" && <EvaluationPage />}
    </Layout>
  );
}

export default App;
