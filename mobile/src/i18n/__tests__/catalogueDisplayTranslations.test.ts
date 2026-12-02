import i18n from '..';

describe('localized catalogue display constants', () => {
  afterEach(async () => { await i18n.changeLanguage('en'); });

  it.each([
    ['id', 'Besok', 'Utara', 'Cahaya rendah'],
    ['ru', 'Завтра', 'Север', 'Слабое освещение'],
    ['tr', 'Yarın', 'Kuzey', 'Az ışık'],
  ])('%s has native due, orientation and light labels without fallback', async (language, tomorrow, north, low) => {
    await i18n.changeLanguage(language);
    expect(i18n.getResource(language, 'translation', 'home.due.tomorrow')).toBe(tomorrow);
    expect(i18n.t('home.due.tomorrow')).toBe(tomorrow);
    expect(i18n.t('plantDetails.info.orientations.N')).toBe(north);
    expect(i18n.t('createPlant.step04.modal.levels.low')).toBe(low);
  });

  it.each([
    ['pl', 1, '1 zadanie'], ['pl', 2, '2 zadania'], ['pl', 5, '5 zadań'],
    ['ru', 1, '1 задача'], ['ru', 2, '2 задачи'], ['ru', 5, '5 задач'],
    ['id', 2, '2 tugas'], ['tr', 2, '2 görev'], ['ar', 2, 'مهمتان'],
    ['zh', 2, '2 项任务'], ['ja', 2, '2 件のタスク'], ['ko', 2, '작업 2개'],
  ])('%s task count %s uses the correct local form', async (language, count, expected) => {
    await i18n.changeLanguage(language as string);
    expect(i18n.t('home.groups.tasks', { count })).toBe(expected);
  });
});
