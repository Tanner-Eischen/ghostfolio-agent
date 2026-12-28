import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AgentWorkspace } from './AgentWorkspace';
import { MemberContext } from '../contexts/app-mode';
import { AppModeProvider } from '../contexts/AppModeContext';
import { chatApi, healthApi, repoApi, sessionsApi, toolsApi, type ChatResponse, type SessionHistory } from '../api/client';

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function answer(response: string): ChatResponse {
  return {
    response, session_id: 'server-session', confidence: null, confidence_level: 'NOT_SCORED',
    tool_calls: [{ name: 'risk_assessment', args: {} }], tool_outputs: [],
    verification_passed: false, requires_escalation: true, processing_time_ms: 1,
  };
}

beforeEach(() => {
  vi.spyOn(healthApi, 'check').mockResolvedValue({
    status: 'healthy', version: 'test', environment: 'test', agent_ready: true,
    dependencies: { openai: false, langsmith: false, ghostfolio: false, tracing_enabled: false },
  });
  vi.spyOn(repoApi, 'listConnections').mockResolvedValue({ connections: [] });
  vi.spyOn(toolsApi, 'list').mockResolvedValue([]);
  vi.spyOn(sessionsApi, 'list').mockResolvedValue({ sessions: [
    { session_id: 'session-A', message_count: 2, last_accessed: null },
    { session_id: 'session-B', message_count: 2, last_accessed: null },
  ] });
});

async function openWorkspace() {
  const view = render(<AppModeProvider><AgentWorkspace /></AppModeProvider>);
  await screen.findByPlaceholderText('Ask about your portfolio...');
  return view;
}

function send(text: string) {
  fireEvent.change(screen.getByPlaceholderText('Ask about your portfolio...'), { target: { value: text } });
  fireEvent.click(screen.getByRole('button', { name: 'Send message' }));
}

describe('chat security and verification', () => {
  it('does not insert raw user/model HTML and visibly retains failed checks and tool names', async () => {
    const payload = '<img src=x onerror="globalThis.compromised=1"><script>alert(1)</script>';
    vi.spyOn(chatApi, 'send').mockResolvedValue(answer(`**Result** ${payload} [unsafe](javascript:alert)`));
    const { container } = await openWorkspace();
    send(payload);
    await screen.findByText('Result');
    expect(container.querySelector('img, script, [onerror]')).toBeNull();
    expect(screen.getByText('Result').tagName).toBe('STRONG');
    expect(screen.getByText('unsafe')).not.toHaveAttribute('href', expect.stringMatching(/^javascript:/));
    expect(screen.getByText('Verification failed — check the underlying data.')).toBeVisible();
    expect(screen.getByText('Human review required.')).toBeVisible();
    expect(screen.getByText('Confidence not scored.')).toBeVisible();
    expect(screen.getByText('risk_assessment')).toBeVisible();
  });

  it('applies the same safe rendering to restored history without inventing verification status', async () => {
    vi.spyOn(sessionsApi, 'get').mockResolvedValue({ session_id: 'session-A', message_count: 2, messages: [
      { role: 'user', content: 'Saved <img src=x onerror="alert(1)">' },
      { role: 'assistant', content: 'History <iframe src="https://example.invalid">bad</iframe>' },
    ] });
    const { container } = await openWorkspace();
    fireEvent.click(screen.getByRole('button', { name: /session-A/ }));
    await screen.findByText(/Verification status unavailable/);
    expect(container.querySelector('img, iframe, [onerror]')).toBeNull();
  });

  it('preserves failed verification, escalation reasons, and tool names in restored conversations', async () => {
    vi.spyOn(sessionsApi, 'get').mockResolvedValue({ session_id: 'session-A', message_count: 1, messages: [
      { role: 'assistant', content: 'Saved answer', confidence: null, verification_passed: false,
        requires_escalation: true, escalation_triggers: ['Portfolio totals disagree'],
        tool_calls: [{ name: 'portfolio_analysis', args: {} }], run_id: 'saved-run' },
    ] });
    await openWorkspace();
    fireEvent.click(screen.getByRole('button', { name: /session-A/ }));
    await screen.findByText('Saved answer');
    expect(screen.getByText('Verification failed — check the underlying data.')).toBeVisible();
    expect(screen.getByText('Human review required.')).toBeVisible();
    expect(screen.getByText('Portfolio totals disagree')).toBeVisible();
    expect(screen.getByText('portfolio_analysis')).toBeVisible();
    expect(screen.getByText('Confidence not scored.')).toBeVisible();
    expect(screen.queryByText(/Verification status unavailable/)).not.toBeInTheDocument();
  });
});

describe('conversation isolation', () => {
  it('ignores old replies after New chat, without clearing the next request busy state', async () => {
    const first = deferred<ChatResponse>();
    const second = deferred<ChatResponse>();
    const request = vi.spyOn(chatApi, 'send').mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    await openWorkspace();
    send('Question in A');
    fireEvent.click(screen.getByRole('button', { name: /New chat/ }));
    expect(request.mock.calls[0][1]?.aborted).toBe(true);
    send('Question in B');
    await act(async () => { first.resolve(answer('Old reply from A')); });
    expect(screen.queryByText('Old reply from A')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('Ask about your portfolio...')).toBeDisabled();
    await act(async () => { second.resolve(answer('Reply for B')); });
    expect(await screen.findByText('Reply for B')).toBeVisible();
    expect(request.mock.calls[0][0].session_id).not.toBe(request.mock.calls[1][0].session_id);
  });

  it('ignores an older session load when a newer session finishes first', async () => {
    const first = deferred<SessionHistory>();
    const second = deferred<SessionHistory>();
    const request = vi.spyOn(sessionsApi, 'get').mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    await openWorkspace();
    fireEvent.click(screen.getByRole('button', { name: /session-A/ }));
    fireEvent.click(screen.getByRole('button', { name: /session-B/ }));
    expect(request.mock.calls[0][1]?.aborted).toBe(true);
    await act(async () => { second.resolve({ session_id: 'session-B', message_count: 1, messages: [{ role: 'user', content: 'B history' }] }); });
    await act(async () => { first.resolve({ session_id: 'session-A', message_count: 1, messages: [{ role: 'user', content: 'A history' }] }); });
    expect(screen.getByText('B history')).toBeVisible();
    expect(screen.queryByText('A history')).not.toBeInTheDocument();
  });

  it('does not restore pending history after New chat and aborts pending chat on unmount', async () => {
    const history = deferred<SessionHistory>();
    vi.spyOn(sessionsApi, 'get').mockReturnValue(history.promise);
    const request = vi.spyOn(chatApi, 'send').mockReturnValue(new Promise(() => {}));
    const view = await openWorkspace();
    fireEvent.click(screen.getByRole('button', { name: /session-A/ }));
    fireEvent.click(screen.getByRole('button', { name: /New chat/ }));
    await act(async () => { history.resolve({ session_id: 'session-A', message_count: 1, messages: [{ role: 'user', content: 'Stale history' }] }); });
    expect(screen.queryByText('Stale history')).not.toBeInTheDocument();
    send('Pending request');
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    view.unmount();
    expect(request.mock.calls[0][1]?.aborted).toBe(true);
  });
});

it('shows per-call timings and evidence without loading developer APIs for members', async () => {
  const reply: ChatResponse = {
    ...answer('Demo data. You hold 3 shares of MSFT.'),
    answer_format: 'recovered',
    draft_verification_passed: false,
    verification_passed: true,
    requires_escalation: false,
    evidence_refs: [{ source: 'portfolio_analysis', result_index: 0, field: 'holdings.MSFT.quantity', unit: 'shares' }],
    execution: {
      events: [
        { kind: 'tool', name: 'portfolio_analysis', origin: 'model', status: 'ok', ms: 4 },
        { kind: 'tool', name: 'portfolio_analysis', origin: 'app', status: 'ok', ms: 17 },
      ],
      model_calls: 2, elapsed_ms: 320, missing_usage: 1,
      input_tokens: 122, output_tokens: 9, estimated_usd: null,
    },
  };
  vi.spyOn(chatApi, 'send').mockResolvedValue(reply);
  render(<MemberContext.Provider value><AppModeProvider><AgentWorkspace /></AppModeProvider></MemberContext.Provider>);
  await screen.findByPlaceholderText('Ask about your portfolio...');
  send('How many shares do I hold?');
  fireEvent.click(await screen.findByText('How this answer was checked'));
  expect(screen.getByText(/Draft rejected/)).toBeVisible();
  expect(screen.getByText(/holdings.MSFT.quantity/)).toBeVisible();
  expect(screen.getByText(/Model tool · portfolio_analysis/)).toBeVisible();
  expect(screen.getByText(/App lookup · portfolio_analysis/)).toBeVisible();
  expect(screen.getByText('17 ms')).toBeVisible();
  expect(screen.getByText(/122 input and 9 output/)).toBeVisible();
  expect(repoApi.listConnections).not.toHaveBeenCalled();
  expect(toolsApi.list).not.toHaveBeenCalled();
});
