from django.contrib.auth.backends import ModelBackend


class AccountsBackend(ModelBackend):
    """Marks sessions created by Accounts SSO login. It never authenticates credentials itself."""

    def authenticate(self, request, **kwargs):
        return None
