class Session (object):

    def __init__(self, link):
        self.link = link
        self.buf = []
        self.eof = False

    def _on_data(self, m):
        self.buf.append(m)

    def _on_eof(self, m):
        self.eof = True
        print 'eof on', m

    def read(self):
        if self.eof:
            return None
        return self.buf.pop(0)
