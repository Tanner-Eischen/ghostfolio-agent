import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { VerificationEvals } from './VerificationEvals';
import { AppModeContext } from '../contexts/app-mode';
import { evalsApi, verificationApi, type EvalResult, type EvalSummary } from '../api/client';

const summary: EvalSummary = {
  total_cases: 1, passed: 0, failed: 1, pass_rate: 0, avg_latency_ms: 5, hallucination_rate: null,
};
const result: EvalResult = {
  case_id: 'case-1', category: 'mvp', passed: false, score: 0, duration_ms: 5,
  input: 'Audit prompt', response: 'Audit answer', confidence: 40,
  tool_calls: ['portfolio_analysis'], tool_call_details: [{ tool: 'portfolio_analysis', input: { account_id: 'A' } }],
  tool_outputs: [{ total_value: 25 }],
  criteria_results: [{ id: 'criterion-1', description: 'Correct total', check_type: 'field_matches', expected: 30, actual: 25, passed: false }],
};

beforeEach(() => {
  vi.spyOn(verificationApi, 'getConfig').mockResolvedValue({
    fact_checking: true, hallucination_detection: true, confidence_scoring: true,
    hitl_enabled: false, confidence_threshold: 70,
  });
  vi.spyOn(evalsApi, 'getCases').mockResolvedValue([{ id: 'case-1', name: 'Audit case', description: 'Fixture case', category: 'mvp' }]);
  vi.spyOn(evalsApi, 'getResults').mockResolvedValue({ summary, results: [result] });
});

function openEvals() {
  return render(<AppModeContext.Provider value={{ appMode: 'developer', setAppMode: vi.fn() }}>
    <MemoryRouter><VerificationEvals /></MemoryRouter>
  </AppModeContext.Provider>);
}

it('displays detailed evaluation evidence and labels unmeasured rates honestly', async () => {
  openEvals();
  fireEvent.click(await screen.findByText('Audit case'));
  expect(screen.getByText('Not measured')).toBeVisible();
  expect(screen.queryByText('Low risk')).not.toBeInTheDocument();
  expect(screen.getByText(/Audit prompt/)).toBeVisible();
  expect(screen.getByText('Audit answer')).toBeVisible();
  expect(screen.getByText('criterion-1: Correct total')).toBeVisible();
  expect(screen.getAllByText('portfolio_analysis').length).toBeGreaterThan(0);
  expect(screen.getByText(/total_value/)).toBeVisible();
});

it('fetches completed results once after the synchronous eval response', async () => {
  const run = vi.spyOn(evalsApi, 'runAll').mockResolvedValue({ run_id: 'run-1', status: 'completed' });
  openEvals();
  await screen.findByText('Audit case');
  fireEvent.click(screen.getByRole('button', { name: /Run free checks/ }));
  await waitFor(() => expect(evalsApi.getResults).toHaveBeenCalledTimes(2));
  expect(evalsApi.getResults).toHaveBeenLastCalledWith('run-1');
  expect(run).toHaveBeenCalledWith(expect.objectContaining({ confidence_threshold: 70 }));
  await waitFor(() => expect(screen.getByRole('button', { name: /Run free checks/ })).toBeEnabled());
});

it('renders a completed evaluation with disabled confidence scoring without treating null as zero', async () => {
  vi.mocked(evalsApi.getResults).mockResolvedValue({ summary, results: [{ ...result, confidence: null }] });
  openEvals();
  fireEvent.click(await screen.findByText('Audit case'));
  expect(screen.getByText('Confidence not scored')).toBeVisible();
  expect(screen.getByText('Audit answer')).toBeVisible();
});

it('shows separate application controls and opens a historical run by ID', async () => {
  vi.mocked(evalsApi.getResults).mockResolvedValueOnce({
    run_id: 'app', suite: 'application-v1', config_used: { model: 'scripted' },
    runs: ['app', 'older'].map(run_id => ({
      run_id, timestamp: '2026-11-15T00:00:00Z', suite: 'application-v1', model: 'scripted', total: 2,
    })),
    metrics: { tasks: {count: 1, total: 2}, false_accepts: {count: 0, total: 12} },
    summary, results: [{...result, case_id: 'quote-pair-mutated'}],
  });
  openEvals();
  expect(await screen.findByText('quote-pair-mutated')).toBeVisible();
  expect(screen.getByText(/Model accuracy is unmeasured/)).toBeVisible();
  expect(screen.getByText('0 / 12')).toBeVisible();
  fireEvent.change(screen.getByRole('combobox', {name: /Evaluation run/}), {target: {value: 'older'}});
  expect(await screen.findByText('Audit case')).toBeVisible();
  expect(evalsApi.getResults).toHaveBeenLastCalledWith('older');
});
