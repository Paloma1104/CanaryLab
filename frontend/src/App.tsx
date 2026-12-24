import { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { SCAN_API_URL } from './api';
import { Layout } from './components/Layout';
import { MethodPage } from './pages/MethodPage';
import { ReportPage } from './pages/ReportPage';
import { ReviewQueuePage } from './pages/ReviewQueuePage';
import { RunListPage } from './pages/RunListPage';
import { TestModelPage } from './pages/TestModelPage';
import { TranscriptPage } from './pages/TranscriptPage';

// The chart library is more than half of the JavaScript, so only the chart page downloads it.
const ChartsPage = lazy(() => import('./pages/ChartsPage').then((m) => ({ default: m.ChartsPage })));
const ScanResultPage = lazy(() =>
  import('./pages/ScanResultPage').then((m) => ({ default: m.ScanResultPage }))
);

// Without a scan service (local and Docker dashboards) the run list is the useful start page.
const HOME = SCAN_API_URL ? '/test-model' : '/runs';

export function App() {
  return (
    <BrowserRouter>
      <Layout>
        <Suspense
          fallback={
            <div className="arcane-card p-10 text-center font-mono text-sm text-muted">Loading…</div>
          }
        >
          <Routes>
            <Route path="/" element={<Navigate to={HOME} replace />} />
            <Route path="/test-model" element={<TestModelPage />} />
            <Route path="/test-model/:id" element={<ScanResultPage />} />
            <Route path="/runs" element={<RunListPage />} />
            <Route path="/runs/:runId" element={<ReportPage />} />
            <Route path="/charts" element={<ChartsPage />} />
            <Route path="/transcripts/:episodeKey" element={<TranscriptPage />} />
            <Route path="/review" element={<ReviewQueuePage />} />
            <Route path="/method" element={<MethodPage />} />
            {/* The Compare tab was removed: old links go to the run list. */}
            <Route path="/compare" element={<Navigate to="/runs" replace />} />
          </Routes>
        </Suspense>
      </Layout>
    </BrowserRouter>
  );
}

export default App;
