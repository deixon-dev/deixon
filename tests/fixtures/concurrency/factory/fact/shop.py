import typing


def build(objcls, *args):
    return objcls(*args)


class DLMgr:
    def __init__(self):
        self.cb = None


class Downloader:
    def __init__(self):
        self.middleware: DLMgr = build(DLMgr)

    def close(self):
        self.middleware.cb = None

    def fetch(self):
        self.middleware.cb = lambda: 1


class MailSender:
    def __init__(self):
        self.outbox = []


class Parser:
    def __init__(self):
        self.rules = []


class QueueProtocol(typing.Protocol):
    def get(self): ...


def make_other():
    mail = build(MailSender)
    parser = build(Parser)
    return mail, parser


def make_proto():
    return build(QP)
