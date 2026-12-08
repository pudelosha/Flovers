import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import process from "node:process";

test("translation resource merges preserve shared built-in functions", () => {
  const result = spawnSync(process.execPath, ["--input-type=module", "-e", `
    import i18next from "i18next";
    await i18next.init({ lng: "en", resources: { en: { translation: {} } } });
    i18next.addResourceBundle("en", "translation", { hasOwnProperty: { call: "corrupted" } }, true, true);
    if (Object.prototype.hasOwnProperty.call({}, "missing") !== false) process.exit(1);
    if (i18next.t("greeting", { defaultValue: "Hello" }) !== "Hello") process.exit(1);
  `], { cwd: new URL("../", import.meta.url), encoding: "utf8", timeout: 5000 });
  assert.equal(result.status, 0, result.stderr || String(result.error || "Translation merge failed"));
});
