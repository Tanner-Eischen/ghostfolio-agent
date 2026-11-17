import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { authApi, healthApi, sessionsApi } from './client';
import { getAccessToken, setAccessToken } from './auth';

beforeEach(() => setAccessToken(''));
afterEach(() => { setAccessToken(''); vi.unstubAllGlobals(); });

describe('authenticated API transport', () => {
  it('sends Bearer credentials only to protected calls and validates a supplied sign-in token', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('owner-token');
    await sessionsApi.list();
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer owner-token');
    await healthApi.check();
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBeUndefined();
    await authApi.verify('candidate-token');
    expect(fetchMock.mock.calls[2][0]).toBe('/api/auth/session');
    expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe('Bearer candidate-token');
    expect(getAccessToken()).toBe('owner-token');
  });

  it('clears the token and tab storage after a protected request is rejected', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{"detail":"Unauthorized"}', { status: 401 })));
    setAccessToken('revoked-token');
    await expect(sessionsApi.list()).rejects.toThrow('Unauthorized');
    expect(getAccessToken()).toBe('');
    expect(sessionStorage.getItem('ghostfolio-access-token')).toBeNull();
  });

  it('does not let a stale unauthorized response sign out a new session', async () => {
    let complete!: (response: Response) => void;
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise<Response>((resolve) => { complete = resolve; })));
    setAccessToken('old-token');
    const request = sessionsApi.list();
    setAccessToken('new-token');
    complete(new Response('{}', { status: 401 }));
    await expect(request).rejects.toThrow();
    expect(getAccessToken()).toBe('new-token');
  });
});
