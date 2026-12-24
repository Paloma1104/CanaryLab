import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { Layout } from './components/Layout';
import { ChartsPage } from './pages/ChartsPage';
import { ComparePage } from './pages/ComparePage';
import { MethodPage } from './pages/MethodPage';
import { ReportPage } from './pages/ReportPage';
import { ReviewQueuePage } from './pages/ReviewQueuePage';
import { RunListPage } from './pages/RunListPage';
import { ScanResultPage } from './pages/ScanResultPage';
import { TestModelPage } from './pages/TestModelPage';
import { TranscriptPage } from './pages/TranscriptPage';

export function App() {
  return (
    <BrowserRouter>
      <Layout>
        <Routes>
          <Route path="/" element={<RunListPage />} />
          <Route path="/runs/:runId" element={<ReportPage />} />
          <Route path="/compare" element={<ComparePage />} />
          <Route path="/charts" element={<ChartsPage />} />
          <Route path="/transcripts/:episodeKey" element={<TranscriptPage />} />
          <Route path="/review" element={<ReviewQueuePage />} />
          <Route path="/method" element={<MethodPage />} />
          <Route path="/test-model" element={<TestModelPage />} />
          <Route path="/test-model/:id" element={<ScanResultPage />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  );
}

export default App;
