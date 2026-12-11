import React from 'react';
import { act, cleanup, fireEvent, render } from '@testing-library/react-native';
import PlantsScreen from '../PlantsScreen';
import { fetchPlantInstances } from '../../../../api/services/plant-instances.service';

const mockT = (key: string, values: any = {}) => values.defaultValue ?? key;
const mockNav = { navigate: jest.fn(), setParams: jest.fn() };
let mockRoute: any = { params: {} };
jest.mock('react-native-fs', () => ({ CachesDirectoryPath: '/cache' }));
jest.mock('@react-native-camera-roll/camera-roll', () => ({ CameraRoll: { save: jest.fn() } }));
jest.mock('react-i18next', () => ({ useTranslation: () => ({ t: mockT }) }));
jest.mock('@react-navigation/native', () => ({
  useNavigation: () => mockNav,
  useRoute: () => mockRoute,
  useFocusEffect: (effect: any) => require('react').useEffect(effect, [effect]),
}));
jest.mock('../../../../api/services/plant-instances.service', () => ({ fetchPlantInstances: jest.fn(), deletePlantInstance: jest.fn() }));
jest.mock('../../../../shared/utils/photoStorage', () => ({ getPlantPhotoUri: jest.fn(async () => null) }));
jest.mock('../../../../shared/hooks/usePlantPhotoPreload', () => ({ usePlantPhotoPreload: () => ({ loading: false }) }));
jest.mock('../../hooks/usePlantEditor', () => ({ usePlantEditor: () => ({ visible: false, loading: false, saving: false, modalProps: {} }) }));
jest.mock('../../../../shared/ui/HeaderPresentation', () => ({ useHeaderContentReady: () => true, ScreenLoadingSpinner: () => null }));
jest.mock('../../../../shared/ui/GlassHeader', () => () => null);
jest.mock('../../components/PlantTile', () => ({ plant }: any) => require('react').createElement(require('react-native').Text, null, plant.name));
jest.mock('../../components/modals/EditPlantModal', () => () => null);
jest.mock('../../../plant-details/components/modals/ChangePlantImageModal', () => () => null);
jest.mock('../../components/modals/PlantQrModal', () => () => null);
jest.mock('../../../../shared/ui/FAB', () => () => null);
jest.mock('../../components/modals/SearchPlantsModal', () => ({ onApply }: any) => require('react').createElement(require('react-native').Text, { onPress: () => onApply('Fern') }, 'Search Fern'));

beforeEach(() => {
  jest.useFakeTimers(); mockRoute = { params: {} };
  jest.mocked(fetchPlantInstances).mockResolvedValue([
    { id: 1, display_name: 'Fern', location: { id: 1, name: 'Kitchen' } },
    { id: 2, display_name: 'Aloe', location: { id: 2, name: 'Balcony' } },
  ]);
});
afterEach(() => { cleanup(); act(() => jest.runOnlyPendingTimers()); jest.useRealTimers(); });

it('filters loaded plants by a location navigation request and clears an earlier search', async () => {
  const view = render(<PlantsScreen />);
  await act(async () => {});
  expect(view.getByText('Fern')).toBeTruthy();
  expect(view.getByText('Aloe')).toBeTruthy();
  fireEvent.press(view.getByText('Search Fern'));
  expect(view.queryByText('Aloe')).toBeNull();
  mockRoute = { params: { locationFilter: { name: 'Balcony' } } };
  view.rerender(<PlantsScreen />);
  await act(async () => {});
  expect(view.getByText('Aloe')).toBeTruthy();
  expect(view.queryByText('Fern')).toBeNull();
  mockRoute = { params: { locationFilter: { name: 'Kitchen' } } };
  view.rerender(<PlantsScreen />);
  await act(async () => {});
  expect(view.getByText('Fern')).toBeTruthy();
  expect(view.queryByText('Aloe')).toBeNull();
});
