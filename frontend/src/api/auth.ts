const STORAGE_KEY = 'ghostfolio-access-token';
const listeners = new Set<() => void>();

function readToken(): string {
  try {
    return sessionStorage.getItem(STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

let token = readToken();

export function getAccessToken(): string {
  return token;
}

export function setAccessToken(value: string): void {
  token = value.trim();
  try {
    if (token) sessionStorage.setItem(STORAGE_KEY, token);
    else sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Private browsing may disallow storage; retain access only in memory.
  }
  listeners.forEach((notify) => notify());
}

export function subscribeToAuth(notify: () => void): () => void {
  listeners.add(notify);
  return () => listeners.delete(notify);
}
