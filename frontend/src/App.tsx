import { Link, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { EmptyState } from "./components/EmptyState";
import HomePage from "./pages/HomePage";
import CasesPage from "./pages/CasesPage";
import CaseDetailPage from "./pages/CaseDetailPage";
import LibraryPage from "./pages/LibraryPage";
import EvaluatePage from "./pages/EvaluatePage";
import RunDetailPage from "./pages/RunDetailPage";
import JourneyPage from "./pages/JourneyPage";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<HomePage />} />
        <Route path="cases" element={<CasesPage />} />
        <Route path="cases/:caseId" element={<CaseDetailPage />} />
        <Route path="library" element={<LibraryPage />} />
        <Route path="evaluate" element={<EvaluatePage />} />
        <Route path="evaluate/:runId" element={<RunDetailPage />} />
        <Route path="journey/:seriesId" element={<JourneyPage />} />
        <Route
          path="*"
          element={
            <EmptyState
              title="Page not found"
              action={
                <Link to="/" className="text-blue-600 underline">
                  Go home
                </Link>
              }
            />
          }
        />
      </Route>
    </Routes>
  );
}
