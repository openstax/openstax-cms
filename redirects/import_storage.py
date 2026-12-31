import zlib
from base64 import urlsafe_b64decode, urlsafe_b64encode

from wagtail.contrib.redirects.tmp_storages import BaseStorage


class ConfirmFormStorage(BaseStorage):
    """Keeps an uploaded import file in the confirm form instead of on the server.

    Wagtail signs the storage's name into a hidden field on that form, so using the
    contents as the name lets any worker finish the import.
    """

    def save(self, data, mode=None):
        # The view takes the name's basename, so it can't contain a slash
        self.name = urlsafe_b64encode(zlib.compress(data)).decode()

    def read(self, read_mode='r'):
        return zlib.decompress(urlsafe_b64decode(self.name))

    def remove(self):
        pass
