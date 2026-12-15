import i18n from '..';

it.each(['en', 'pl', 'de', 'it', 'fr', 'es', 'pt', 'ar', 'hi', 'zh', 'ja', 'ko', 'id', 'ru', 'tr'])
  ('%s has complete contact safety strings without relying on fallback', language => {
    const reference = i18n.getResource('en', 'translation', 'sharing.safety');
    const translated = i18n.getResource(language, 'translation', 'sharing.safety');
    const check = (expected: Record<string, any>, actual: Record<string, any>) => {
      expect(Object.keys(actual).sort()).toEqual(Object.keys(expected).sort());
      for (const [key, value] of Object.entries(expected)) {
        if (typeof value === 'string') {
          expect(typeof actual[key]).toBe('string'); expect(actual[key].trim().length).toBeGreaterThan(0);
          expect(actual[key].match(/{{\w+}}/g) ?? []).toEqual(value.match(/{{\w+}}/g) ?? []);
        } else check(value, actual[key]);
      }
    };
    check(reference, translated);
    for (const key of ['contactsUserBlocked', 'contactsUserUnblocked', 'contactsUserReported']) {
      expect(i18n.getResource(language, 'translation', `sharing.toasts.${key}`)).toEqual(expect.any(String));
    }
    expect(i18n.getResource(language, 'translation', 'sharing.errors.invitationUnavailable')).toEqual(expect.any(String));
  });
