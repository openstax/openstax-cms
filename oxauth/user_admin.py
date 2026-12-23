from django import forms
from django.core.exceptions import ValidationError
from wagtail.users.forms import UserEditForm
from wagtail.users.views.users import EditView, UserViewSet

from . import sso
from .models import OpenStaxUserProfile


class AccountsUserEditForm(UserEditForm):
    accounts_uuid = forms.UUIDField(
        required=False,
        label='OpenStax Accounts UUID',
        help_text="Copy it from the UUID row on this person's page in the OpenStax Accounts admin. "
                  'Their OpenStax login then signs them in as this CMS user. Leave it blank to unlink them.',
    )

    def __init__(self, *args, for_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        profile = OpenStaxUserProfile.objects.filter(user=self.instance).first() if self.instance.pk else None
        self.initial['accounts_uuid'] = profile.openstax_accounts_uuid if profile else None
        if not (for_user and for_user.is_superuser):
            self.fields['accounts_uuid'].disabled = True
        self.account_id = None

    def clean_accounts_uuid(self):
        account_uuid = self.cleaned_data.get('accounts_uuid')
        if account_uuid is None or 'accounts_uuid' not in self.changed_data:
            return account_uuid
        other = (OpenStaxUserProfile.objects.select_related('user')
                 .filter(openstax_accounts_uuid=account_uuid).exclude(user=self.instance).first())
        if other:
            raise ValidationError(
                f'This UUID is already linked to the CMS user "{other.user.get_username()}". '
                'Clear it on that user first.')
        try:
            account = sso.find_account_by_uuid(account_uuid)
        except sso.AccountsUnavailable:
            raise ValidationError("Couldn't reach OpenStax Accounts to check this UUID. Try again in a minute.")
        if account is None:
            raise ValidationError('No OpenStax account has this UUID.')
        self.account_id = account['id']
        return account_uuid

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit and 'accounts_uuid' in self.changed_data:
            account_uuid = self.cleaned_data['accounts_uuid']
            if account_uuid is None:
                OpenStaxUserProfile.objects.filter(user=user).delete()
            else:
                OpenStaxUserProfile.objects.update_or_create(
                    user=user,
                    defaults={'openstax_accounts_uuid': account_uuid, 'openstax_accounts_id': self.account_id})
        return user


class AccountsUserEditView(EditView):
    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'for_user': self.request.user}


class AccountsUserViewSet(UserViewSet):
    edit_view_class = AccountsUserEditView

    def get_form_class(self, for_update=False):
        return AccountsUserEditForm if for_update else super().get_form_class(for_update)
