import React from 'react';
import { act, fireEvent, render } from '@testing-library/react-native';
import ChangeEmailModal from '../ChangeEmailModal';
import { changeMyEmail } from '../../../../../api/services/profile.service';

let mockSession = 1;
const mockUpdateUser = jest.fn(async () => undefined);
jest.mock('../../../../../app/providers/useAuth', () => ({ useAuth: () => ({ updateUser: mockUpdateUser }) }));
jest.mock('../../../../../api/client', () => ({ getAuthSessionId: () => mockSession }));
jest.mock('../../../../../api/services/profile.service', () => ({ changeMyEmail: jest.fn() }));
const requestChange = changeMyEmail as jest.Mock;

function setup() {
  const onClose = jest.fn(), showToast = jest.fn();
  const view = render(<ChangeEmailModal visible onClose={onClose} showToast={showToast} />);
  fireEvent.changeText(view.getByPlaceholderText('profileModals.prompts.changeEmail.newEmailPlaceholder'), 'new@example.test');
  fireEvent.changeText(view.getByPlaceholderText('profileModals.prompts.changeEmail.currentPasswordPlaceholder'), 'current-password');
  return { ...view, onClose, showToast };
}
beforeEach(() => { jest.clearAllMocks(); requestChange.mockReset(); mockSession = 1; });

it('keeps the existing login address while confirmation is pending', async () => {
  requestChange.mockResolvedValue({ status: 'success', data: { email: 'old@example.test', confirmation_required: true } });
  const view = setup();
  await act(async () => { fireEvent.press(view.getByText('profile.common.change')); });
  expect(requestChange).toHaveBeenCalledWith({ new_email: 'new@example.test', password: 'current-password' }, { auth: true });
  expect(mockUpdateUser).not.toHaveBeenCalled();
  expect(view.showToast).toHaveBeenCalledWith('profileModals.toasts.emailConfirmationSent', 'success');
  expect(view.onClose).toHaveBeenCalledTimes(1);
});

it('still supports the previous backend response', async () => {
  requestChange.mockResolvedValue({ status: 'success', message: 'Email updated', data: { email: 'new@example.test' } });
  const view = setup();
  await act(async () => { fireEvent.press(view.getByText('profile.common.change')); });
  expect(mockUpdateUser).toHaveBeenCalledWith({ email: 'new@example.test' }, 1);
  expect(view.showToast).toHaveBeenCalledWith('Email updated', 'success');
});

it('leaves the form open after throttling without pretending confirmation was sent', async () => {
  requestChange.mockRejectedValue({ status: 429 });
  const view = setup();
  await act(async () => { fireEvent.press(view.getByText('profile.common.change')); });
  expect(mockUpdateUser).not.toHaveBeenCalled();
  expect(view.onClose).not.toHaveBeenCalled();
  expect(view.showToast).toHaveBeenCalledWith('profileModals.toasts.emailConfirmationRateLimited', 'error');
});

it('does not apply an old request to a newer signed-in account', async () => {
  let finish!: (value: unknown) => void;
  requestChange.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
  const view = setup();
  fireEvent.press(view.getByText('profile.common.change'));
  mockSession = 2;
  await act(async () => { finish({ data: { email: 'old@example.test', confirmation_required: true } }); });
  expect(mockUpdateUser).not.toHaveBeenCalled();
  expect(view.showToast).not.toHaveBeenCalled();
  expect(view.onClose).not.toHaveBeenCalled();
});
