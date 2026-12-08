/** Public support messages have their own sender address and never require an app session. */
export async function sendPublicContact(baseUrl, payload, signal, fetchImpl = fetch) {
  // An old caller may still provide copy_to_user. Public submissions never ask
  // the service to deliver copies to the supplied, unverified sender address.
  const { email, subject, message, lang, website } = payload;
  const response = await fetchImpl(`${baseUrl.replace(/\/+$/, "")}/profile/support/public-contact/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, subject, message, lang, website }),
    signal,
  });
  const json = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(json?.message || `HTTP ${response.status}`);
    error.status = response.status;
    error.payload = json;
    throw error;
  }
  return json;
}
