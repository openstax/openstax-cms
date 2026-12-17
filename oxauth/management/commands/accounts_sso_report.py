import csv

import requests
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from openstax_accounts.functions import get_token

COLUMNS = [
    'username', 'email', 'full_name', 'is_superuser', 'is_staff', 'cms_groups', 'last_login',
    'linked_uuid', 'accounts_uuid', 'accounts_cms_roles', 'suggested_roles',
    'missing_roles', 'status',
]
STATUSES = [
    'READY', 'NEEDS_ROLES', 'NO_ACCOUNT', 'MULTIPLE_ACCOUNTS', 'NO_EMAIL',
    'UUID_MISMATCH', 'LOOKUP_FAILED',
]


def suggested_roles(user, group_names):
    roles = []
    if user.is_superuser:
        roles.append('admin')
    elif user.is_staff:
        roles.append('staff')
    return roles + [g for g in group_names if g not in roles]


class Command(BaseCommand):
    help = (
        'Write a CSV of active CMS users with their OpenStax Accounts match, '
        'current CMS roles in Accounts, and the roles they should get. '
        'Read-only: changes nothing in the CMS or in Accounts.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--output', help='Write the CSV to this path instead of stdout.')
        parser.add_argument('--include-inactive', action='store_true',
                            help='Include users who are marked inactive.')
        parser.add_argument('--skip-lookup', action='store_true',
                            help='Do not call Accounts. Fill only the CMS columns and leave status blank.')

    def handle(self, *args, **options):
        users = User.objects.all()
        if not options['include_inactive']:
            users = users.filter(is_active=True)
        users = users.order_by('-last_login', 'username').prefetch_related('groups').select_related('openstaxuserprofile')
        # Postgres sorts NULLs first on DESC; push never-logged-in users last.
        users = sorted(users, key=lambda u: u.last_login is None)

        lookup = not options['skip_lookup']
        self.token = get_token()['access_token'] if lookup else None
        self.app_name = getattr(settings, 'ACCOUNTS_CMS_APP_NAME', 'OpenStax CMS')

        out = open(options['output'], 'w', newline='') if options['output'] else self.stdout
        counts = {}
        try:
            writer = csv.DictWriter(out, fieldnames=COLUMNS)
            writer.writeheader()
            for user in users:
                row = self.build_row(user, lookup)
                counts[row['status']] = counts.get(row['status'], 0) + 1
                writer.writerow(row)
        finally:
            if options['output']:
                out.close()

        self.stderr.write('Summary:')
        for status in STATUSES if lookup else ['']:
            if counts.get(status):
                self.stderr.write(f'  {status or "(no lookup)"}: {counts[status]}')

    def build_row(self, user, lookup):
        email = (user.email or '').strip()
        group_names = sorted(g.name for g in user.groups.all())
        suggested = suggested_roles(user, group_names)
        profile = getattr(user, 'openstaxuserprofile', None)
        row = {
            'username': user.username,
            'email': email,
            'full_name': user.get_full_name(),
            'is_superuser': user.is_superuser,
            'is_staff': user.is_staff,
            'cms_groups': ';'.join(group_names),
            'last_login': user.last_login.date().isoformat() if user.last_login else '',
            'linked_uuid': str(profile.openstax_accounts_uuid) if profile else '',
            'accounts_uuid': '',
            'accounts_cms_roles': '',
            'suggested_roles': ';'.join(suggested),
            'missing_roles': '',
            'status': '',
        }
        if not lookup:
            return row
        if not email:
            row['status'] = 'NO_EMAIL'
            return row

        try:
            matches = self.find_accounts(email)
        except (requests.RequestException, ValueError):
            row['status'] = 'LOOKUP_FAILED'
            return row

        if not matches:
            row['status'] = 'NO_ACCOUNT'
            return row
        if len(matches) > 1:
            row['status'] = 'MULTIPLE_ACCOUNTS'
            return row

        match = matches[0]
        row['accounts_uuid'] = match.get('uuid') or ''
        roles = self.cms_roles(match)
        row['accounts_cms_roles'] = ';'.join(roles)
        have = {r.lower() for r in roles}
        missing = [r for r in suggested if r.lower() not in have]
        row['missing_roles'] = ';'.join(missing)

        if row['linked_uuid'] and row['linked_uuid'].lower() != row['accounts_uuid'].lower():
            row['status'] = 'UUID_MISMATCH'
        else:
            row['status'] = 'NEEDS_ROLES' if missing else 'READY'
        return row

    def find_accounts(self, email):
        response = requests.get(
            settings.USERS_QUERY.rstrip('?'),
            params={'q': f'email:{email}', 'access_token': self.token},
            timeout=10,
        )
        response.raise_for_status()
        items = response.json().get('items', [])
        return items

    def cms_roles(self, account):
        for app in account.get('applications') or []:
            if app.get('name') == self.app_name:
                return list(app.get('roles') or [])
        return []
