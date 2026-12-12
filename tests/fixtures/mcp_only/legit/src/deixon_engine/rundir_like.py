"""A module-level call that is not an entry point: a process-wide side effect.

The scan must not refuse it: ``_install_tempdir_shim`` is not a program, and the module
reads no command line.
"""


def _install_tempdir_shim():
    return None


_install_tempdir_shim()
