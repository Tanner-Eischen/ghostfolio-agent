import { useState, useSyncExternalStore, type FormEvent, type ReactNode } from 'react';
import { authApi } from '../api/client';
import { getAccessToken, setAccessToken, subscribeToAuth } from '../api/auth';

export function AuthGate({ children, onBack }: { children: ReactNode; onBack?: () => void }) {
  const token = useSyncExternalStore(subscribeToAuth, getAccessToken, () => '');
  const [input, setInput] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  async function signIn(event: FormEvent) {
    event.preventDefault();
    if (!input.trim() || pending) return;
    setPending(true);
    setError('');
    try {
      await authApi.verify(input.trim());
      setAccessToken(input);
      setInput('');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Sign in failed.');
    } finally {
      setPending(false);
    }
  }

  if (token) return children;

  return (
    <main className="min-h-screen bg-background-dark text-slate-100 flex items-center justify-center p-6">
      <form onSubmit={signIn} className="w-full max-w-md space-y-4 rounded-xl border border-surface-border bg-surface-dark p-6">
        <h1 className="text-xl font-semibold">Sign in to Ghostfolio Agent</h1>
        <p className="text-sm text-slate-400">Enter your app access token. Owners use API_ACCESS_TOKEN. Members use the token their server administrator provided. Your Ghostfolio token and model key stay on the server. Access lasts for this tab.</p>
        <label className="block text-sm" htmlFor="access-token">Access token</label>
        <input id="access-token" type="password" autoComplete="off" value={input}
          onChange={(event) => setInput(event.target.value)} disabled={pending}
          className="w-full rounded border border-surface-border bg-surface-darker p-3" />
        {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
        <button type="submit" disabled={pending || !input.trim()} className="rounded bg-primary px-4 py-2 disabled:opacity-50">
          {pending ? 'Signing in…' : 'Sign in'}
        </button>
        {onBack && <button type="button" className="ml-4 text-sm text-slate-300 underline" onClick={onBack}>Back to demo</button>}
      </form>
    </main>
  );
}
