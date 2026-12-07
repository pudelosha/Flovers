import React from 'react';
import { act, fireEvent, render } from '@testing-library/react-native';
import ChangePasswordModal from '../ChangePasswordModal';
import { changeMyPassword } from '../../../../../api/services/profile.service';

jest.mock('../../../../../api/services/profile.service', () => ({ changeMyPassword: jest.fn() }));

it('explains a rejected weak password without closing the modal', async () => {
  (changeMyPassword as jest.Mock).mockRejectedValue({ status: 400, body: {
    message: 'Password change failed.', errors: { new_password: ['Choose a less common password.'] },
  } });
  const onClose = jest.fn(), showToast = jest.fn();
  const view = render(<ChangePasswordModal visible onClose={onClose} showToast={showToast} />);
  fireEvent.changeText(view.getByPlaceholderText('profileModals.prompts.changePassword.currentPasswordPlaceholder'), 'current-password');
  fireEvent.changeText(view.getByPlaceholderText('profileModals.prompts.changePassword.newPasswordPlaceholder'), 'password123');
  fireEvent.changeText(view.getByPlaceholderText('profileModals.prompts.changePassword.confirmNewPasswordPlaceholder'), 'password123');
  await act(async () => { fireEvent.press(view.getByText('profileModals.prompts.changePassword.update')); });
  expect(showToast).toHaveBeenCalledWith('Choose a less common password.', 'error');
  expect(onClose).not.toHaveBeenCalled();
});
