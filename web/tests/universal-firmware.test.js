import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { LANGS } from '../src/config.js';

for (const language of LANGS) {
  test(`${language}: app, email and web describe the same USB/BLE firmware flow`, async () => {
    const read = async path => JSON.parse(await readFile(new URL(path, import.meta.url), 'utf8'));
    const app = (await read(`../../mobile/src/i18n/locales/${language}/readingsModals.json`)).readingsModals;
    const docs = (await read(`../src/locales/${language}/docs_readings.json`)).docs_readings;
    const schemas = await read(`../src/locales/${language}/schemas.json`);
    const email = await read(`../../backend/i18n/locales/${language}/email/readings.device_code.json`);
    assert.equal(email.intro_line1, docs.sections[10].body[0]);
    assert.equal(email.intro_line2, docs.sections[10].body[1]);
    assert.equal(app.deviceDetails.description, email.intro_line1 + ' ' + docs.sections[10].body[2] + ' ' + email.label_hint);
    assert.match(email.intro_line1, /USB/);
    assert.match(email.intro_line1, /BLE/);
    assert.match(email.intro_line2, /NVS/);
    assert.match(email.intro_line2, /DIY/);
    assert.match(email.intro_line2, /BLE/);
    assert.match(email.label_hint, /device-qr\.png/);
    assert.equal(schemas.generatedFirmware.desc[0], email.intro_line1);
    assert.equal(schemas.generatedFirmware.codeLabel, 'flovers-universal-esp32c3.zip');
  });
}

test('Schemas shows a complete bundle rather than a hardcoded legacy sketch', async () => {
  const source = await readFile(new URL('../src/routes/Schemas.jsx', import.meta.url), 'utf8');
  assert.ok(source.includes('FloversUniversal.h'));
  assert.ok(source.includes('FloversValidation.h'));
  assert.ok(source.includes('FloversPersonalization.h'));
  assert.ok(!source.includes('firmware-example.ino?raw'));
});
