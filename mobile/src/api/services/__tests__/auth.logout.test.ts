import { revokeRefreshToken } from "../auth.service";
import { configureTokenRefresh, onUnauthorized, setAuthToken } from "../../client";

function response(status: number) {
  return { ok: status < 400, status, headers: { get: () => "application/json" }, text: async () => "" } as unknown as Response;
}

describe("refresh-token remote logout", () => {
  let fetchMock: jest.Mock;
  let failed: jest.Mock;
  let unauthorized: jest.Mock;
  let unsubscribe: () => void;
  beforeEach(() => {
    fetchMock = jest.fn(); globalThis.fetch = fetchMock;
    failed = jest.fn(); unauthorized = jest.fn();
    unsubscribe = onUnauthorized(unauthorized);
    configureTokenRefresh({ getRefreshToken: async () => "new-refresh", onAccessTokenRefreshed: jest.fn(), onRefreshFailed: failed });
    setAuthToken("new-access");
  });
  afterEach(() => { unsubscribe(); configureTokenRefresh(null); setAuthToken(null); jest.useRealTimers(); });

  it("sends only the old refresh snapshot in a POST body without current-session credentials", async () => {
    fetchMock.mockResolvedValue(response(204));
    await revokeRefreshToken("old-refresh");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/auth\/logout\/$/);
    expect(url).not.toContain("old-refresh");
    expect(options.method).toBe("POST");
    expect(JSON.parse(options.body)).toEqual({ refresh: "old-refresh" });
    expect(options.headers.Authorization).toBeUndefined();
  });

  it("does not send a request without a refresh credential", async () => {
    await revokeRefreshToken(null);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([401, 403, 429, 503])("never refreshes or logs out a newer session after revocation failure %s", async status => {
    fetchMock.mockResolvedValue(response(status));
    await expect(revokeRefreshToken("old-refresh")).rejects.toMatchObject({ status });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(failed).not.toHaveBeenCalled(); expect(unauthorized).not.toHaveBeenCalled();
  });

  it("times out an unresponsive request without retrying or invoking global logout", async () => {
    jest.useFakeTimers();
    fetchMock.mockReturnValue(new Promise(() => {}));
    const failure = revokeRefreshToken("old-refresh").catch(error => error);
    await jest.advanceTimersByTimeAsync(5001);
    await expect(failure).resolves.toMatchObject({ status: 408 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    expect(failed).not.toHaveBeenCalled(); expect(unauthorized).not.toHaveBeenCalled();
  });
});
