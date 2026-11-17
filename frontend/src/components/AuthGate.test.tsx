import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AuthGate } from './AuthGate';
import { authApi } from '../api/client';
import { getAccessToken, setAccessToken } from '../api/auth';

beforeEach(() => setAccessToken(''));
afterEach(() => setAccessToken(''));

it('mounts private content only after token validation and removes it on signout', async () => {
  let finish!: (response: { authenticated: boolean }) => void;
  const verify = vi.spyOn(authApi, 'verify').mockReturnValue(new Promise((resolve) => { finish = resolve; }));
  render(<AuthGate><p>Private portfolio</p></AuthGate>);
  expect(screen.queryByText('Private portfolio')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Access token'), { target: { value: 'owner-token' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
  expect(verify).toHaveBeenCalledWith('owner-token');
  expect(getAccessToken()).toBe('');
  await act(async () => { finish({ authenticated: true }); });
  expect(screen.getByText('Private portfolio')).toBeVisible();
  act(() => setAccessToken(''));
  expect(screen.queryByText('Private portfolio')).not.toBeInTheDocument();
  expect(screen.getByLabelText('Access token')).toHaveValue('');
});

it('keeps private content unmounted when authentication fails', async () => {
  vi.spyOn(authApi, 'verify').mockRejectedValue(new Error('Invalid access token'));
  render(<AuthGate><p>Private portfolio</p></AuthGate>);
  fireEvent.change(screen.getByLabelText('Access token'), { target: { value: 'invalid' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid access token');
  expect(screen.queryByText('Private portfolio')).not.toBeInTheDocument();
  expect(getAccessToken()).toBe('');
});
