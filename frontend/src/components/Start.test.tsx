import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { getAccessToken, setAccessToken } from '../api/auth';
import { authApi, setupApi } from '../api/client';
import { Start } from './Start';

beforeEach(() => {
  setAccessToken('');
  vi.spyOn(setupApi, 'example').mockImplementation(async id => ({
    id, accepted: id === 'balance' || id === 'quote', reason: 'Checked locally',
  }));
});
afterEach(() => setAccessToken(''));

it('runs only public checks before sign-in and keeps the private workspace unmounted', async () => {
  const auth = vi.spyOn(authApi, 'verify');
  const status = vi.spyOn(setupApi, 'status');
  render(<Start><p>Owner workspace</p></Start>);
  await screen.findByText('Claim accepted');
  fireEvent.click(screen.getByRole('button', { name: 'Portfolio total $180' }));
  expect(await screen.findByText('Claim rejected')).toBeVisible();
  expect(auth).not.toHaveBeenCalled();
  expect(status).not.toHaveBeenCalled();
  expect(screen.queryByText('Owner workspace')).not.toBeInTheDocument();
});

it('keeps the owner signed in when Ghostfolio rejects its own token', async () => {
  setAccessToken('owner');
  vi.spyOn(setupApi, 'status').mockResolvedValue({ model: false, sample: false });
  vi.spyOn(setupApi, 'check').mockResolvedValue({ status: 'rejected', next_step: 'Replace token' });
  render(<Start><p>Owner workspace</p></Start>);
  fireEvent.click(await screen.findByText('Verify connection'));
  expect(await screen.findByText('REJECTED')).toBeVisible();
  expect(getAccessToken()).toBe('owner');
  expect(screen.queryByText('Open personal chat')).not.toBeInTheDocument();
  expect(screen.queryByText('Owner workspace')).not.toBeInTheDocument();
  fireEvent.click(screen.getByText('Sign out'));
  expect(await screen.findByText('Claim accepted')).toBeVisible();
  expect(getAccessToken()).toBe('');
});

it('requires an explicit choice to open personal chat after a successful check', async () => {
  setAccessToken('owner');
  vi.spyOn(setupApi, 'status').mockResolvedValue({ model: true, sample: false });
  vi.spyOn(setupApi, 'check').mockResolvedValue({ status: 'connected', next_step: 'Ready' });
  render(<Start><p>Owner workspace</p></Start>);
  fireEvent.click(await screen.findByText('Verify connection'));
  const open = await screen.findByText('Open personal chat');
  expect(screen.queryByText('Owner workspace')).not.toBeInTheDocument();
  fireEvent.click(open);
  expect(screen.getByText('Owner workspace')).toBeVisible();
});
