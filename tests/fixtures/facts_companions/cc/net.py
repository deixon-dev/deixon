"""Two race proposals linked only through a call (BrokerConnection._send ->
KafkaProtocol.send_request), and a long claim. Read statically, never run."""
import threading


class Protocol:
    def __init__(self):
        self.sent = 0
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self):
        self.sent = 0

    def send_request(self, request):
        """Counts one request. The counter is never reset while a request is being encoded by another caller, so a reader of the counter always sees every request that was handed to this protocol object before the read began, including the ones still waiting in the encoder's buffer, which matters."""
        self.sent = self.sent + 1


class Connection:
    def __init__(self):
        self.protocol = Protocol()
        self.state = "idle"
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        self.state = "polling"

    def _send(self, request):
        self.state = "sending"
        self.protocol.send_request(request)

    def send(self, request):
        self._send(request)


class Unrelated:
    def __init__(self):
        self.ticks = 0
        threading.Thread(target=self._tick, daemon=True).start()

    def _tick(self):
        self.ticks = self.ticks + 1

    def tick(self):
        self.ticks = self.ticks + 1
