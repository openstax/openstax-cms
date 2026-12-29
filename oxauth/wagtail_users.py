from wagtail.users.apps import WagtailUsersAppConfig


class WagtailUsersConfig(WagtailUsersAppConfig):
    """Replaces wagtail.users in INSTALLED_APPS so the user editor gets the Accounts UUID field."""

    user_viewset = 'oxauth.user_admin.AccountsUserViewSet'
