import { fetchReadingsFeed } from '../readings.service';
import { configureTokenRefresh, request, setAuthToken } from '../../client';

beforeEach(() => {
  setAuthToken(null);
  configureTokenRefresh(null);
  globalThis.fetch = jest.fn().mockResolvedValue({
    ok: true, status: 200,
    headers: { get: () => 'application/json' },
    text: async () => JSON.stringify({ device: { id: 9 }, readings: [] }),
  });
});

afterEach(() => { configureTokenRefresh(null); setAuthToken(null); });

it('sends legacy feed credentials only in headers through the real HTTP adapter', async () => {
  const secret = 'synthetic-legacy-secret';
  const deviceKey = 'SYNTHKEY';
  await expect(fetchReadingsFeed({ secret, deviceKey, deviceId: 9, from: '2026-12-01T00:00:00Z' }, { auth: false }))
    .resolves.toMatchObject({ device: { id: 9 }, readings: [] });
  const [url, options] = jest.mocked(fetch).mock.calls[0];
  expect(String(url)).toContain('/readings/feed/?device_id=9&from=');
  expect(String(url)).not.toContain(secret);
  expect(String(url)).not.toContain(deviceKey);
  expect(String(url)).not.toContain('secret=');
  expect(options).toMatchObject({ method: 'GET', headers: {
    'X-Flovers-Account-Secret': secret, 'X-Flovers-Device-Key': deviceKey,
  } });
  expect(options?.body).toBeUndefined();
  expect(options?.headers).not.toHaveProperty('Authorization');
});

it('does not attach a previous feed credential to subsequent ordinary requests', async () => {
  await fetchReadingsFeed({ secret: 'first-secret', deviceKey: 'FIRST' }, { auth: false });
  setAuthToken('current-mobile-access');
  await request('/profile/settings/', 'GET', undefined, { auth: true });
  const [, options] = jest.mocked(fetch).mock.calls[1];
  expect(options?.headers).toHaveProperty('Authorization', 'Bearer current-mobile-access');
  expect(options?.headers).not.toHaveProperty('X-Flovers-Account-Secret');
  expect(options?.headers).not.toHaveProperty('X-Flovers-Device-Key');
});
