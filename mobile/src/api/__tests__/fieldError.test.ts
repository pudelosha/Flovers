import { fieldError } from '../fieldError';

it('extracts provider field errors without replacing them with a generic API message', () => {
  expect(fieldError({ body: { message: 'Registration failed', errors: { password: ['Password is too common.'] } } }, 'password'))
    .toBe('Password is too common.');
  expect(fieldError({ body: { errors: { new_password: 'Use a different password.' } } }, 'new_password')).toBe('Use a different password.');
});

it.each([null, new Error('Offline'), {}, { body: null }, { body: { errors: null } }, { body: { errors: { password: [123] } } }])(
  'does not invent a field error when it is absent', (error) => { expect(fieldError(error, 'password')).toBeUndefined(); },
);
