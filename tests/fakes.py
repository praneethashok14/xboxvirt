"""Stand-ins for a uinput device so tests run without /dev/uinput."""

from types import SimpleNamespace


class FakeDevice:
    def __init__(self):
        self.events = []  # (type, code, value)
        self.syns = 0
        self.closed = False
        self.pending = []  # events the "kernel" sends us
        self.uploads = {}
        self.erases = {}
        self.ended = []

    def write(self, etype, code, value):
        self.events.append((etype, code, value))

    def syn(self):
        self.syns += 1

    def close(self):
        self.closed = True

    def fileno(self):
        return -1

    def read(self):
        if not self.pending:
            raise BlockingIOError()
        events, self.pending = self.pending, []
        return iter(events)

    def begin_upload(self, request_id):
        return self.uploads[request_id]

    def end_upload(self, upload):
        self.ended.append(("upload", upload.retval))

    def begin_erase(self, request_id):
        return self.erases[request_id]

    def end_erase(self, erase):
        self.ended.append(("erase", erase.retval))


def event(etype, code, value):
    return SimpleNamespace(type=etype, code=code, value=value)
