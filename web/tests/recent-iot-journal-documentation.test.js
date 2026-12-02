import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { LANGS } from '../src/config.js';

const documents = ['docs_readings', 'docs_scanner', 'docs_task_history', 'docs_readings_history', 'docs_create_plant_wizard', 'docs_plant_details'];
async function load(language, name) {
  return JSON.parse(await readFile(new URL(`../src/locales/${language}/${name}.json`, import.meta.url), 'utf8'))[name];
}

for (const language of LANGS) {
  test(`${language}: current IoT, gallery and wizard documentation is complete without English fallback`, async () => {
    for (const name of documents) {
      const local = await load(language, name);
      const english = await load('en', name);
      assert.equal(local.sections.length, english.sections.length);
      for (let index = 0; index < english.sections.length; index += 1) {
        const section = local.sections[index];
        assert.ok(section.heading.trim());
        assert.equal(section.body.length, english.sections[index].body.length, `${name} section ${index}`);
        assert.ok(section.body.every(text => typeof text === 'string' && text.trim()));
      }
    }
    const readings = await load(language, 'docs_readings');
    assert.match(readings.sections[7].body[2], /60/);
    assert.match(readings.sections[0].body.join(' '), /ESP32/);
    const scanner = await load(language, 'docs_scanner');
    // Chinese uses 二维码 rather than the Latin abbreviation QR.
    assert.match(scanner.sections[4].body[0], /[→←]/);
    const journal = await load(language, 'docs_task_history');
    assert.equal(journal.sections[4].body.length, 3);
    if (language !== 'en') {
      const englishJournal = await load('en', 'docs_task_history');
      assert.notEqual(journal.sections[4].body[1], englishJournal.sections[4].body[1]);
    }
  });
}
