class Settings:
    """Settings: class-level defaults a deployment may override."""

    job_lookahead = 0
    read_bytes = 8192

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
