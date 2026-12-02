import i18next from 'i18next';
import { request } from '../client';

jest.mock('i18next', () => ({ __esModule: true, default: { language: 'en', resolvedLanguage: undefined } }));

describe('API request language', () => {
  const originalFetch = globalThis.fetch;
  afterEach(() => { globalThis.fetch = originalFetch; });

  it.each(['id-ID', 'ru-RU', 'tr-TR', 'pl'])('sends the active %s locale to localize error prose', async language => {
    i18next.language = language;
    const fetchMock = jest.fn().mockResolvedValue({
      ok: true, status: 200, headers: { get: () => 'application/json' },
      text: async () => JSON.stringify({ ok: true }),
    });
    globalThis.fetch = fetchMock;
    await expect(request('/test/', 'GET')).resolves.toEqual({ ok: true });
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/test\/$/);
    expect(fetchMock.mock.calls[0][1].method).toBe('GET');
    expect(fetchMock.mock.calls[0][1].headers['Accept-Language']).toBe(language);
  });
});
