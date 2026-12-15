import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { transform } from "esbuild";

const source = await readFile(new URL("../src/components/ScrollToTop.jsx", import.meta.url), "utf8");
const { code } = await transform(source, { loader: "jsx", format: "cjs" });

function navigate(hash, availableIds = ["page-top", "account-deletion", "data-deletion"]) {
  const calls = [];
  const frames = [];
  const elements = Object.fromEntries(availableIds.map(id => [id, {
    scrollIntoView: options => calls.push({ id, action: "scroll", options }),
    focus: options => calls.push({ id, action: "focus", options }),
  }]));
  const globals = {
    document: { getElementById: id => elements[id] || null },
    window: { scrollTo: options => calls.push({ action: "window-scroll", options }) },
    requestAnimationFrame: callback => frames.push(callback),
  };
  const originals = Object.fromEntries(Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  let effect;
  try {
    Object.assign(globalThis, globals);
    const module = { exports: {} };
    new Function("require", "module", "exports", code)(name => {
      if (name === "react") return { useEffect: callback => { effect = callback; } };
      if (name === "react-router-dom") return { useLocation: () => ({ pathname: "/en/contact", key: "visit", hash }) };
      throw new Error("Unexpected module: " + name);
    }, module, module.exports);
    module.exports.default();
    effect();
    while (frames.length) frames.shift()();
    return calls;
  } finally {
    for (const [key, descriptor] of Object.entries(originals)) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  }
}

for (const id of ["account-deletion", "data-deletion"]) {
  test(`direct ${id} link scrolls and focuses its section instead of the page top`, () => {
    assert.deepEqual(navigate("#" + id), [
      { id, action: "scroll", options: { block: "start", behavior: "auto" } },
      { id, action: "focus", options: { preventScroll: true } },
    ]);
  });
}

test("ordinary navigation still scrolls to the top", () => {
  assert.equal(navigate("")[0].id, "page-top");
});

test("unavailable or malformed fragments safely fall back to the top", () => {
  for (const hash of ["#not-present", "#%E0%A4%A"]) {
    assert.equal(navigate(hash)[0].id, "page-top");
  }
  assert.deepEqual(navigate("", []), [{ action: "window-scroll", options: { top: 0, left: 0, behavior: "auto" } }]);
});
