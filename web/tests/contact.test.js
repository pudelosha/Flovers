import test from "node:test";
import assert from "node:assert/strict";
import { sendPublicContact } from "../src/shared/contact.js";

test("public contact sends a sender address and locale without application credentials", async () => {
  const payload = { email: "sender@example.com", subject: "Help", message: "My question", lang: "pl", website: "" };
  const controller = new AbortController();
  let sent;
  const result = await sendPublicContact("https://api.example.com/", payload, controller.signal, async (url, options) => {
    sent = { url, options };
    return { ok: true, json: async () => ({ status: "success", message: "Message sent." }) };
  });
  assert.equal(sent.url, "https://api.example.com/profile/support/public-contact/");
  assert.equal(sent.options.method, "POST");
  assert.deepEqual(JSON.parse(sent.options.body), payload);
  assert.equal(sent.options.signal, controller.signal);
  assert.equal(sent.options.headers.Authorization, undefined);
  assert.equal(result.status, "success");
});

test("public contact never forwards legacy copy requests or arbitrary delivery destinations", async () => {
  const payload = { email: "sender@example.com", subject: "Help", message: "Question", lang: "en",
    copy_to_user: true, to_email: "victim@example.com", cc: ["victim@example.com"], bcc: ["victim@example.com"] };
  let sent;
  await sendPublicContact("https://api.example.com", payload, undefined, async (_, options) => {
    sent = JSON.parse(options.body);
    return { ok: true, json: async () => ({ status: "success" }) };
  });
  assert.deepEqual(sent, { email: payload.email, subject: payload.subject, message: payload.message, lang: "en" });
  assert.equal(payload.copy_to_user, true, "The caller's object is not mutated");
});

test("public contact preserves throttling and validation statuses for the form", async () => {
  for (const status of [400, 429, 503]) {
    await assert.rejects(sendPublicContact("https://api.example.com", {}, undefined, async () => ({
      ok: false, status, json: async () => ({ detail: "Unavailable" }),
    })), error => error.status === status);
  }
});
