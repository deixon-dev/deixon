"""Third-party solver tools, fetched verified instead of bundled.

The tree ships no third-party binaries (Apache source-release rule):
``jars.yaml`` beside this file pins each tool's upstream URL, sha256,
version, and license, and optionally a ``mirror``: the same bytes as a
release asset of this project, tried first (an upstream that rebuilds a
release under the same tag would otherwise break the pin). ``resolve_jar`` finds a jar in (1) ``DX_TOOLS_DIR``,
(2) the package ``tools/`` dir (developer checkouts, CI caches), or (3)
the user cache — downloading to the cache with hash verification when
absent. ``resolve_apalache`` does the same for the Apalache release
archive, then extracts it under the cache. A hash mismatch re-downloads
once, then refuses: a corrupt solver must never silently judge.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import urllib.request
from pathlib import Path

import yaml

from ..errors import BackendUnavailable

MANIFEST = Path(__file__).resolve().parent / "jars.yaml"


def manifest() -> dict:
    try:
        return yaml.safe_load(MANIFEST.read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise BackendUnavailable(f"cannot read jar manifest {MANIFEST}: {exc}")


def cache_dir() -> Path:
    """The tools cache: ``DX_TOOLS_DIR``, else ``<home>/tools`` (``home.deixon_home``)."""
    from ..home import deixon_home
    return Path(os.environ.get("DX_TOOLS_DIR") or deixon_home() / "tools")


def package_tools() -> Path:
    return Path(__file__).resolve().parent


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def mirror_token() -> str | None:
    """A GitHub token for the project mirror, if the operator set one. Sent only to
    the mirror URL, never upstream."""
    return os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or None


def _request(url: str, auth: bool) -> urllib.request.Request:
    req = urllib.request.Request(url)
    if auth:
        if url.startswith("https://api.github.com/"):
            req.add_header("Accept", "application/octet-stream")
        if (token := mirror_token()):
            req.add_header("Authorization", f"Bearer {token}")
    return req


def download(url: str, dest: Path, sha256: str, *, auth: bool = False) -> Path:
    """Fetch ``url`` to ``dest``, verifying the hash (file:// allowed, for tests).
    With ``auth``, a GH_TOKEN/GITHUB_TOKEN from the environment is sent: the mirror
    lives on GitHub, which answers unauthenticated asset reads on a private
    repository with 404."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with urllib.request.urlopen(_request(url, auth), timeout=300) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        hint = ""
        if auth and getattr(exc, "code", None) == 404 and not mirror_token():
            hint = (" (the project mirror needs authentication while the repository is private: "
                    "set GH_TOKEN)")
        raise BackendUnavailable(f"cannot download {url}: {exc}{hint}")
    if sha256_file(tmp) != sha256:
        tmp.unlink(missing_ok=True)
        raise BackendUnavailable(f"hash mismatch downloading {url}: refusing the bytes")
    tmp.replace(dest)
    return dest


def resolve_jar(name: str, *, fetch: bool = True) -> Path | None:
    """The jar's path, downloading verified bytes to the cache when absent.

    With ``fetch=False`` returns None instead of downloading (for digests).
    Raises BackendUnavailable when the jar is missing and cannot be fetched,
    or when present bytes fail verification.
    """
    candidates = [package_tools() / name, cache_dir() / name]
    if os.environ.get("DX_TOOLS_DIR"):
        candidates = [Path(os.environ["DX_TOOLS_DIR"]) / name] + candidates
    entry = manifest().get(name, {})
    want = entry.get("sha256", "")
    for path in candidates:
        if path.is_file():
            if want and sha256_file(path) != want:
                if path.parent == cache_dir() and fetch:
                    path.unlink(missing_ok=True)
                    break
                raise BackendUnavailable(f"{name} at {path} fails its pinned hash: refusing the bytes")
            return path
    urls = sources(entry)
    if not fetch or not urls:
        if fetch:
            raise BackendUnavailable(f"{name} is missing and no upstream URL is pinned for it")
        return None
    errors = []
    for url in urls:                    # every source must give the pinned bytes; none is trusted on its word
        try:
            return download(url, cache_dir() / name, want,
                            auth=(url == entry.get("mirror") or url == entry.get("mirror_api")))
        except BackendUnavailable as exc:
            errors.append(str(exc))
    raise BackendUnavailable(
        f"{name} is missing ({'; '.join(errors)}); place it in {cache_dir()} "
        f"(sha256 {want}) or set DX_TOOLS_DIR")


def sources(entry: dict) -> list[str]:
    """Download URLs in the order tried: the project's mirror, then upstream. With a
    token set, the mirror's API asset URL goes first (browser download links reject
    bearer tokens on private repositories)."""
    urls = [u for u in (entry.get("mirror"), entry.get("url")) if u]
    if mirror_token() and entry.get("mirror_api"):
        urls = [entry["mirror_api"]] + urls
    return urls


APALACHE_TGZ = "apalache.tgz"
APALACHE_VERSION_STAMP = ".pinned-version"


def resolve_apalache(*, fetch: bool = True) -> Path | None:
    """Path of the ``apalache-mc`` binary, or None with ``fetch=False``.

    ``APALACHE_MC`` names a binary outright (the operator's explicit
    choice, used as-is). Otherwise the pinned release archive is resolved
    exactly like the jars and extracted under ``<cache>/apalache/``; a
    stale or partial extraction (wrong version stamp, no binary) is wiped
    and re-extracted. Raises BackendUnavailable when the binary cannot be
    produced.
    """
    override = os.environ.get("APALACHE_MC")
    if override:
        path = Path(override)
        if path.is_file() and os.access(path, os.X_OK):
            return path
        raise BackendUnavailable(f"APALACHE_MC={override} is not an executable file")
    tgz = resolve_jar(APALACHE_TGZ, fetch=fetch)
    if tgz is None:
        return None
    version = str(manifest().get(APALACHE_TGZ, {}).get("version", ""))
    root = cache_dir() / "apalache"
    binary = next(iter(sorted(root.glob("apalache-*/bin/apalache-mc"))), None)
    stamp_ok = (root / APALACHE_VERSION_STAMP).is_file() and \
        (root / APALACHE_VERSION_STAMP).read_text().strip() == version
    if binary is None or not stamp_ok:
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        try:
            with tarfile.open(tgz, "r:gz") as tf:
                tf.extractall(path=root, filter="data")
        except (tarfile.TarError, OSError) as exc:
            shutil.rmtree(root, ignore_errors=True)
            raise BackendUnavailable(f"cannot extract {tgz}: {exc}") from None
        binary = next(iter(sorted(root.glob("apalache-*/bin/apalache-mc"))), None)
        if binary is None or not os.access(binary, os.X_OK):
            shutil.rmtree(root, ignore_errors=True)
            raise BackendUnavailable(f"{tgz} extracted without an executable apalache-mc")
        (root / APALACHE_VERSION_STAMP).write_text(version)
    return binary
