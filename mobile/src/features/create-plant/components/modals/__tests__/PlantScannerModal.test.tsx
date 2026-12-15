import React from 'react';
import { act, fireEvent, render, waitFor } from '@testing-library/react-native';
import { Alert, PermissionsAndroid, Platform } from 'react-native';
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

it.each([28, 32, 33, 36])('selects a recognition photo on Android %s without camera or gallery permission', async version => {
  jest.spyOn(Platform, 'Version', 'get').mockReturnValue(version);
  const request = jest.spyOn(PermissionsAndroid, 'request').mockResolvedValue(PermissionsAndroid.RESULTS.DENIED);
  const requestMultiple = jest.spyOn(PermissionsAndroid, 'requestMultiple').mockResolvedValue({} as Awaited<ReturnType<typeof PermissionsAndroid.requestMultiple>>);
  (launchImageLibrary as jest.Mock).mockResolvedValue({ assets: [{ uri: 'content://picker/plant.jpg' }] });
  const view = render(<PlantScannerModal visible onClose={jest.fn()} />);

  await act(async () => { fireEvent.press(view.getByText('From gallery')); });

  expect(request).not.toHaveBeenCalled();
  expect(requestMultiple).not.toHaveBeenCalled();
  expect(launchImageLibrary).toHaveBeenCalledWith(expect.objectContaining({ mediaType: 'photo', selectionLimit: 1 }));
  expect(launchCamera).not.toHaveBeenCalled();
  expect(view.getByText('Recognize plant')).toBeEnabled();
});

it('requests only camera permission before taking a private recognition photo', async () => {
  const view = render(<PlantScannerModal visible onClose={jest.fn()} />);
  (launchCamera as jest.Mock).mockResolvedValue({ assets: [{ uri: 'file:///camera/plant.jpg' }] });

  await act(async () => { fireEvent.press(view.getByText('Take a photo')); });

  expect(PermissionsAndroid.requestMultiple).toHaveBeenCalledWith([PermissionsAndroid.PERMISSIONS.CAMERA]);
  expect(launchCamera).toHaveBeenCalledWith(expect.objectContaining({ saveToPhotos: false }));
  expect(view.getByText('Recognize plant')).toBeEnabled();
});

it('explains camera denial while still allowing a photo from the system picker', async () => {
  const permission = PermissionsAndroid.PERMISSIONS.CAMERA;
  jest.spyOn(PermissionsAndroid, 'requestMultiple').mockResolvedValue({ [permission]: PermissionsAndroid.RESULTS.DENIED } as Awaited<ReturnType<typeof PermissionsAndroid.requestMultiple>>);
  const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  const view = render(<PlantScannerModal visible onClose={jest.fn()} />);

  await act(async () => { fireEvent.press(view.getByText('Take a photo')); });

  expect(launchCamera).not.toHaveBeenCalled();
  expect(alert).toHaveBeenCalledWith('Permission required', 'Please allow camera access to take a photo.');
  expect(view.getByText('Recognize plant')).toBeDisabled();

  (launchImageLibrary as jest.Mock).mockResolvedValue({ assets: [{ uri: 'content://picker/plant.jpg' }] });
  await act(async () => { fireEvent.press(view.getByText('From gallery')); });

  expect(PermissionsAndroid.requestMultiple).toHaveBeenCalledTimes(1);
  expect(view.getByText('Recognize plant')).toBeEnabled();
});

it('keeps the previous selection when the user cancels the system picker', async () => {
  (launchImageLibrary as jest.Mock)
    .mockResolvedValueOnce({ assets: [{ uri: 'content://picker/plant.jpg' }] })
    .mockResolvedValueOnce({ didCancel: true });
  const view = render(<PlantScannerModal visible onClose={jest.fn()} />);

  await act(async () => { fireEvent.press(view.getByText('From gallery')); });
  await act(async () => { fireEvent.press(view.getByText('From gallery')); });

  expect(view.getByText('Recognize plant')).toBeEnabled();
  expect(PermissionsAndroid.requestMultiple).not.toHaveBeenCalled();
});
