from link import Link


class SecureLink (Link):

    def _on_auth(self, m):
        self.authed = True

    _handlers = Link._handlers.copy()
    _handlers.update({
        20: _on_auth,
        })
