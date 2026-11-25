"""A packaging Dockerfile is noted, not deciding (the Dockerfile half of the packaging rule).
Fixtures are synthetic, written to ``tmp_path`` and read statically."""

import textwrap

from deixon_engine.deploy.infer import library_reading, no_deployment, propose


def _write(root, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


SETUP = """\
    from setuptools import setup
    setup(name='bar', packages=['bar'], entry_points={'console_scripts': ['bar=bar.cli:main']})
    """

# a library's packaging image: a FROM line with a runtime the engine reads, exposed ports, and no
# ENTRYPOINT or CMD: the image packages the library (and doubles as a base image) but runs nothing.
PACKAGING = """\
    FROM crux/python:onbuild
    MAINTAINER tests <tests@example.com>
    EXPOSE 80 8000 443
    VOLUME /var/www
    """


def _lib(root, docker: str) -> None:
    _write(root, {"setup.py": SETUP, "bar/__init__.py": "", "bar/cli.py": "def main():\n    pass\n",
                  "Dockerfile": docker})


def test_an_exposed_port_with_no_command_is_a_packaging_image(tmp_path):
    """EXPOSE without ENTRYPOINT/CMD does not make the library a service (was a ``default`` profile from the
    image's runtime): nothing is proposed, and the Dockerfile is noted, not deciding."""
    _lib(tmp_path, PACKAGING)
    assert propose(tmp_path, "bar") == {}
    out = no_deployment(tmp_path, "bar")
    assert [q["profile"] for q in out["questions"]] == ["library", "library", "library"]
    [noted] = out["noted"]
    assert noted.startswith("Dockerfile (FROM crux/python:onbuild") and "packaging or base image" in noted
    assert "noted, not deciding" in out["note"]
    assert "packaging or base image" in library_reading(tmp_path)["noted"][0]


def test_an_exposed_port_with_a_command_is_still_a_service(tmp_path):
    """Control: the same Dockerfile with a command behind the EXPOSE keeps the old reading (an exposed port
    with something running behind it is a deployed service)."""
    _lib(tmp_path, PACKAGING + 'CMD ["bar"]\n')
    assert propose(tmp_path, "bar") != {}
    assert library_reading(tmp_path) is None
