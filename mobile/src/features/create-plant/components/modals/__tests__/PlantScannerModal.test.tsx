import React from 'react';
import { act, fireEvent, render, waitFor } from '@testing-library/react-native';
import { PermissionsAndroid, Platform } from 'react-native';
import { launchCamera, launchImageLibrary } from 'react-native-image-picker';
import PlantScannerModal from '../PlantScannerModal';

const mockT = (key: string) => key;
jest.mock('react-i18next', () => ({ useTranslation: () => ({ t: mockT }) }));
jest.mock('../../../../../app/providers/LanguageProvider', () => ({
  useLanguage: () => ({ currentLanguage: 'en' }),
}));
jest.mock('../../../../../shared/ui/AppModalFrame', () => ({
  __esModule: true,
  default: (props: any) => props.visible
    ? require('react').createElement(require('react-native').View, {}, props.children)
    : null,
  appModalStyles: {},
}));
jest.mock('react-native-image-picker', () => ({
  launchCamera: jest.fn(), launchImageLibrary: jest.fn(),
}));

beforeEach(() => {
  jest.useFakeTimers();
  jest.replaceProperty(Platform, 'OS', 'android');
  jest.spyOn(PermissionsAndroid, 'requestMultiple').mockImplementation(async permissions =>
    Object.fromEntries(permissions.map(permission => [permission, PermissionsAndroid.RESULTS.GRANTED])) as any);
  (launchCamera as jest.Mock).mockResolvedValue({ didCancel: true });
  (launchImageLibrary as jest.Mock).mockResolvedValue({ didCancel: true });
});

afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
  jest.restoreAllMocks();
  jest.clearAllMocks();
});

it.each([
  ['Take a photo', launchCamera],
  ['From gallery', launchImageLibrary],
])('resizes recognition photos from %s before upload', async (label, picker) => {
  const view = render(<PlantScannerModal visible onClose={jest.fn()} />);
  await act(async () => { fireEvent.press(view.getByText(label)); });
  await waitFor(() => expect(picker).toHaveBeenCalledWith(expect.objectContaining({
    mediaType: 'photo', includeBase64: false,
    maxWidth: 1920, maxHeight: 1920, quality: 0.8,
    assetRepresentationMode: 'compatible',
  })));
  expect(view.getByText('Recognize plant')).toBeDisabled();
});
