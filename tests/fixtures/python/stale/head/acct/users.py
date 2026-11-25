class Users:
    def __init__(self):
        self.by_id = {}
        self.by_name = {}

    def add(self, uid, name):
        self.by_id[uid] = name
        self.by_name[name] = uid

    def name_of(self, uid):
        return self.by_id.get(uid)

    def rename(self, uid, name):
        self.by_id[uid] = name
