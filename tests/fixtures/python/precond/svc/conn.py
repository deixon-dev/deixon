class Conn:
    def start(self):
        self.up = True

    def send(self, data):
        """Sends data. Must be called after start()."""
        return data

    def ping(self):
        return True
