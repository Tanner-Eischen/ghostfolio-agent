import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { Layout } from './components/layout/Layout';
import { AgentWorkspace } from './pages/AgentWorkspace';
import { VerificationEvals } from './pages/VerificationEvals';
import { ObservabilityCost } from './pages/ObservabilityCost';
import { Start } from './components/Start';

function App() {
  return (
    <Start><BrowserRouter>
      <Routes>
        <Route path="/" element={<Layout />}>
          <Route index element={<AgentWorkspace />} />
          <Route path="verification" element={<VerificationEvals />} />
          <Route path="observability" element={<ObservabilityCost />} />
        </Route>
      </Routes>
    </BrowserRouter></Start>
  );
}

export default App;
