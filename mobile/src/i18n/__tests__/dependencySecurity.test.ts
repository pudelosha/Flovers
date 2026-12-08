import i18next from "i18next";

it("merges translation resources without corrupting shared built-in functions", async () => {
  const instance = i18next.createInstance();
  await instance.init({ lng: "en", resources: { en: { translation: {} } } });
  const original = Object.getOwnPropertyDescriptor(Object.prototype.hasOwnProperty, "call");
  try {
    instance.addResourceBundle("en", "translation", { hasOwnProperty: { call: "corrupted" } }, true, true);
    expect(Object.prototype.hasOwnProperty.call({}, "missing")).toBe(false);
    expect(instance.t("greeting", { defaultValue: "Hello" })).toBe("Hello");
  } finally {
    // A regression must fail this test without corrupting subsequent Jest cases.
    if (original) Object.defineProperty(Object.prototype.hasOwnProperty, "call", original);
    else Reflect.deleteProperty(Object.prototype.hasOwnProperty, "call");
  }
});
