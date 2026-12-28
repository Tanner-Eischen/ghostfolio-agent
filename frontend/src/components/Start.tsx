import { MemberContext } from '../contexts/app-mode';
import { useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { getAccessToken, setAccessToken, subscribeToAuth } from '../api/auth';
import { setupApi, type Example } from '../api/client';
import { AuthGate } from './AuthGate';
import './start.css';

const choices = [
  ['balance', 'Portfolio total', '$30,000'],
  ['quote', 'AAPL share price', '$180'],
  ['swapped', 'Portfolio total', '$180'],
  ['invented', 'Portfolio total', '$999'],
];

function Demo({ signIn }: { signIn: () => void }) {
  const [selected, select] = useState('balance');
  const [attempt, retry] = useState(0);
  const [result, setResult] = useState<Example>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setupApi.example(selected, controller.signal)
      .then(value => { if (!controller.signal.aborted) setResult(value); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [selected, attempt]);

  return (
    <main className="start">
      <header>
        <div className="brand"><img alt="" width="34" height="34" src="/mark.svg" />Ghostfolio Agent</div>
        <button className="owner" onClick={signIn}>Owner or member sign in <span aria-hidden="true">↗</span></button>
      </header>
      <div className="intro">
        <p className="eyebrow">Interactive demo · Synthetic data</p>
        <h1>Can you trust the total?</h1>
        <p>A share costs $180. What happens if an assistant calls that your entire portfolio? Choose a claim to run the checker locally.</p>
      </div>
      <div className="demo-grid">
        <section className="ledger" aria-label="Sample portfolio">
          <h2>Sample portfolio</h2>
          <strong>$30,000<span> USD</span></strong>
          <div className="weights" aria-hidden="true"><i /></div>
          <table>
            <thead><tr><th>Holding</th><th>Shares × price</th><th>Value</th></tr></thead>
            <tbody>
              <tr><th><b />AAPL</th><td>50 × $180</td><td>$9,000</td></tr>
              <tr><th><b />MSFT</th><td>50 × $420</td><td>$21,000</td></tr>
            </tbody>
          </table>
          <p>Two positions in one account. All prices and balances are fictional.</p>
        </section>
        <section className="claims">
          <h2>Choose a claim</h2>
          <div className="claim-list">
            {choices.map(([id, label, value]) => (
              <button key={id} aria-label={label + ' ' + value} aria-pressed={selected === id} onClick={() => {
                setFailed(false); setResult(undefined); select(id); retry(n => n + 1);
              }}><i aria-hidden="true" />{label}<strong>{value}</strong></button>
            ))}
          </div>
          <div role="status" aria-live="polite" className={'decision ' + (result?.accepted === false ? 'reject' : '')}>
            {failed ? <><strong>Checker unavailable</strong><p>Check that the backend is running. <button onClick={() => { setFailed(false); retry(n => n + 1); }}>Retry</button></p></>
              : result ? <><strong>{result.accepted ? 'Claim accepted' : 'Claim rejected'}</strong><p>{result.reason}</p></>
              : <p>Checking this claim…</p>}
          </div>
        </section>
      </div>
      <a href="/agent-lab.html" className="lab-link">
        <span><strong>See the agent work</strong><span>Follow a recorded answer or compare three models and see who made each lookup.</span></span>
        <b aria-hidden="true">→</b>
      </a>
      <footer><p>Four fixed examples. No AI calls, sign-in or market feeds.</p>
        <a href="https://github.com/Tanner-Eischen/ghostfolio-agent#owner-setup">Connect your own portfolio ↗</a></footer>
    </main>
  );
}

function Setup({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<{ sample: boolean; model: boolean; member?: boolean }>();
  const [check, setCheck] = useState<{ status: string; next_step: string }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [entered, enter] = useState(false);
  useEffect(() => {
    let active = true;
    setupApi.status().then(value => { if (active) setConfig(value); })
      .catch(() => { if (active) setError('Setup is unavailable. Sign out and try again.'); });
    return () => { active = false; };
  }, []);

  async function verify() {
    setBusy(true); setCheck(undefined); setError('');
    try { setCheck(await setupApi.check()); }
    catch { setError('The connection check failed. Retry in a moment.'); }
    finally { setBusy(false); }
  }
  if (entered && config?.model) return <MemberContext.Provider value={!!config.member}>{children}</MemberContext.Provider>;
  return (
    <main className="start private">
      <header><div className="brand"><img alt="" width="34" height="34" src="/mark.svg" />Ghostfolio Agent</div>
        <button className="owner" onClick={() => setAccessToken('')}>Sign out</button></header>
      <section>
        <p className="eyebrow">{config?.member ? 'Member setup' : 'Owner setup'}</p>
        <h1>{config ? config.sample ? 'Sample data' : 'Your Ghostfolio connection' : 'Checking setup…'}</h1>
        {config && <>
          {config.sample ? <p>To connect your portfolio, set USE_MOCK_DATA=false, GHOSTFOLIO_API_URL and GHOSTFOLIO_ACCESS_TOKEN in the server’s .env file. Restart the server.</p>
            : <><p>Verify access without sharing balances with a model. The server discards the result after checking it.</p>
              <button className="owner" onClick={verify} disabled={busy}>{busy ? 'Checking…' : 'Verify connection'}</button>
              {check && <p role="status"><strong>{check.status.toUpperCase()}</strong> · {check.next_step}</p>}</>}
          <p>Chat sends your question, up to 12 previous chat messages and current tool results, including holdings and balances, to the configured model provider. Provider charges may apply. History stays on this server until deleted. Anyone administering the server can access it.</p>
          {!config.model ? <p>Add OPENAI_API_KEY on the server and restart to enable chat.</p>
            : (config.sample || check?.status === 'connected' || check?.status === 'empty') &&
              <button className="owner" disabled={busy} onClick={() => enter(true)}>{config.sample ? 'Open sample chat' : 'Open personal chat'}</button>}
        </>}
        {error && <p role="alert">{error}</p>}
      </section>
    </main>
  );
}

export function Start({ children }: { children: ReactNode }) {
  const token = useSyncExternalStore(subscribeToAuth, getAccessToken, () => '');
  const [signIn, setSignIn] = useState(false);
  if (token) return <Setup key={token}>{children}</Setup>;
  if (signIn) return <AuthGate onBack={() => setSignIn(false)}>{children}</AuthGate>;
  return <Demo signIn={() => setSignIn(true)} />;
}
