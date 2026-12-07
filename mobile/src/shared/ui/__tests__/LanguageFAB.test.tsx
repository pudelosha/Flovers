import React from 'react';
import { ScrollView, StyleSheet } from 'react-native';
import { act, fireEvent, render, within } from '@testing-library/react-native';
import LanguageFAB from '../LanguageFAB';
const mockChangeLanguage = jest.fn(async () => true);
jest.mock('../../../app/providers/LanguageProvider', () => ({
  useLanguage: () => ({ currentLanguage: 'en', changeLanguage: mockChangeLanguage }),
}));
beforeEach(() => jest.clearAllMocks());
it('puts all languages and the trailing cancel inside the shared full-area scroll view', () => {
  const view = render(<LanguageFAB />);
  fireEvent.press(view.getByTestId('language-fab'));
  const scroll = view.UNSAFE_getByType(ScrollView);
  expect(within(scroll).getByTestId('language-options')).toBeTruthy();
  expect(within(scroll).getByTestId('language-cancel')).toBeTruthy();
  expect(view.getAllByTestId(/^language-option-/)).toHaveLength(15);
  expect(StyleSheet.flatten(view.getByTestId('language-options').props.style).maxHeight).toBeUndefined();
  expect(StyleSheet.flatten(view.getByTestId('app-modal-host').props.style).bottom).toBe(0);
  fireEvent.scroll(scroll, { nativeEvent: { contentOffset: { x: 0, y: 1200 } } });
  fireEvent.press(view.getByTestId('language-cancel'));
  expect(view.queryByTestId('language-options')).toBeNull();
  expect(mockChangeLanguage).not.toHaveBeenCalled();
});
it('allows selecting the final language and closes after success', async () => {
  const view = render(<LanguageFAB />);
  fireEvent.press(view.getByTestId('language-fab'));
  await act(async () => fireEvent.press(view.getByTestId('language-option-tr')));
  expect(mockChangeLanguage).toHaveBeenCalledWith('tr');
  expect(view.queryByTestId('language-options')).toBeNull();
});
