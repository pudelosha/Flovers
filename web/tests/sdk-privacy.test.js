import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transform } from "esbuild";
import { createInstance } from "i18next";
import { LANGS } from "../src/config.js";

const require = createRequire(import.meta.url);
const { I18nextProvider } = require("react-i18next");
const source = await readFile(new URL("../src/routes/PrivacyPolicy.jsx", import.meta.url), "utf8");
const { code } = await transform(source, { loader: "jsx", format: "cjs" });
const module = { exports: {} };
new Function("require", "module", "exports", code)(require, module, module.exports);
const PrivacyPolicy = module.exports.default;
const links = {
  mlKitPrivacy: "https://developers.google.com/ml-kit/terms",
  mlKitData: "https://developers.google.com/ml-kit/android-data-disclosure",
  firebaseData: "https://firebase.google.com/docs/android/play-data-disclosure",
  firebasePrivacy: "https://firebase.google.com/support/privacy",
};
let english;
for (const language of LANGS) {
  test(`${language}: actual privacy route renders translated SDK disclosures and provider links`, async () => {
    const data = JSON.parse(await readFile(new URL(`../src/locales/${language}/privacy-policy.json`, import.meta.url), "utf8"));
    const p = data.privacy;
    const i18n = createInstance();
    await i18n.init({ lng: language, fallbackLng: false, ns: ["privacy-policy"],
      resources: { [language]: { "privacy-policy": data } }, interpolation: { escapeValue: false } });
    const markup = renderToStaticMarkup(React.createElement(I18nextProvider, { i18n }, React.createElement(PrivacyPolicy)));
    const texts = [p.section2.list.at(-1), p.section3.list.at(-1), p.section6.p4,
      p.section6.p5, p.section6.p6, p.section7.p5, p.section8.p3];
    for (const text of texts) {
      assert.ok(typeof text === "string" && text.trim().length > 15);
      assert.ok(!/\uFFFD|\?{2,}/.test(text));
      const escaped = renderToStaticMarkup(React.createElement("p", null, text)).slice(3, -4);
      assert.ok(markup.includes(escaped), "Disclosure is visible, not just stored in a JSON bundle");
    }
    if (language === "en") english = texts;
    else for (let i = 0; i < texts.length; i++) assert.notEqual(texts[i], english[i], "No English fallback paragraph");
    assert.ok(p.section6.p4.includes("ML Kit"));
    assert.ok(p.section6.p6.includes("Firebase") && p.section6.p6.includes("FID"));
    assert.ok(p.section7.p5.includes("HTTPS"));
    assert.equal(p.section11.items.length, 7, "Existing plant and journal image handling remains documented");
    for (const [key, href] of Object.entries(links)) {
      assert.ok(p.sdkLinks[key]?.trim());
      assert.ok(markup.includes(`href="${href}"`));
      assert.ok(markup.includes(renderToStaticMarkup(React.createElement("a", { href }, p.sdkLinks[key]))));
    }
    assert.ok(markup.includes("2026-12-15"));
    assert.ok(!markup.includes("privacy.section") && !markup.includes("privacy.sdkLinks"));
  });
}
