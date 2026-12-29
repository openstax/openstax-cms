from contextlib import ContextDecorator
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from simple_salesforce import Salesforce as SimpleSalesforce


class Salesforce(SimpleSalesforce, ContextDecorator):
    _default_session_key = 0

    def __init__(self, *args, **kwargs):
        session_store = SessionStore(session_key=self._default_session_key)
        if 'sf_instance' in session_store.keys() and 'sf_session_id' in session_store.keys():
            try:
                super(Salesforce, self).__init__(instance=session_store['sf_instance'],
                                                 session_id=session_store['sf_session_id'])
            except:
                raise RuntimeError("salesforce session failed")
        else:
            try:
                super(Salesforce, self).__init__(username=settings.SALESFORCE['username'],
                                                 password=settings.SALESFORCE['password'],
                                                 security_token=settings.SALESFORCE['security_token'],
                                                 domain=settings.SALESFORCE['host'])

            except AttributeError:
                super(Salesforce, self).__init__(*args, **kwargs)
            except TypeError:
                raise RuntimeError("salesforce init failed")
            session_store['sf_instance'] = self.sf_instance
            session_store['sf_session_id'] = self.session_id
            session_store.save()
            self.update_session_key(session_store.session_key)

    @classmethod
    def update_session_key(cls, key):
        cls._default_session_key = key

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if not exc == (None, None, None):
            session_store = SessionStore(session_key=self._default_session_key)
            session_store.delete()
            self.update_session_key(None)
        return False


def surviving_account_id(sf, account_id):
    """Follow a merged Account to the one it was merged into. None if it was deleted outright."""
    for _ in range(5):
        if not account_id or not account_id.isalnum():
            return None
        records = sf.query(f"SELECT IsDeleted, MasterRecordId FROM Account WHERE Id = '{account_id}'",
                           include_deleted=True)['records']
        if not records:
            return None
        if not records[0]['IsDeleted']:
            return account_id
        account_id = records[0]['MasterRecordId']
    return None
