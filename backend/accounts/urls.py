from django.urls import path
from .views import (
    RegisterView, LoginView, LogoutView, ActivateAccountView,
    ResendActivationView, ForgotPasswordView, ResetPasswordView,
    ChangePasswordView, ChangeEmailView,
    DeleteAccountView,
    ConfirmEmailChangeView,
)
from rest_framework_simplejwt.views import TokenRefreshView
from .views_open import open_activate, open_reset_password, open_change_email

urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),
    path("login/",    LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("activate/", ActivateAccountView.as_view(), name="activate"),
    path("resend-activation/", ResendActivationView.as_view(), name="resend-activation"),
    path("forgot-password/",   ForgotPasswordView.as_view(), name="forgot-password"),
    path("reset-password/",    ResetPasswordView.as_view(), name="reset-password"),

    path("change-password/", ChangePasswordView.as_view(), name="change-password"),
    path("change-email/",    ChangeEmailView.as_view(), name="change-email"),
    path("change-email/confirm/", ConfirmEmailChangeView.as_view(), name="confirm-email-change"),
    path("account/", DeleteAccountView.as_view(), name="delete-account"),

    path("open/activate/", open_activate, name="open-activate"),
    path("open/reset-password/", open_reset_password, name="open-reset-password"),
    path("open/change-email/", open_change_email, name="open-change-email"),

    path("token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
]
