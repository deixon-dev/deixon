"""SQLAlchemy schemas and .one() drift asserts."""

import textwrap
from pathlib import Path

from deixon_engine.datamodel.schema import read_schema
from deixon_engine.index.python import build_index

CLASSIC = '''\
from sqlalchemy import Column, Enum, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True)
    role = Column(Enum("admin", "member"))


class Ticket(Base):
    __tablename__ = "tickets"
    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="cascade"), nullable=False)
    title = Column(String, nullable=False)
    owner = relationship("User")
    __table_args__ = (UniqueConstraint("owner_id", "title"),)
'''

MAPPED = '''\
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
'''

READS = '''\
from sqlalchemy import select
from sqlalchemy.orm import Session


def by_email(session: Session, email: str):
    return session.query(User).filter_by(email=email).one()


def by_pair(session: Session, oid: int, title: str):
    return session.query(Ticket).filter(Ticket.owner_id == oid, Ticket.title == title).one()


def by_select(session: Session, name: str):
    return session.scalars(select(User).where(User.name == name)).one()
'''


def _tree(tmp_path: Path, *files: str):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    for i, src in enumerate(files):
        (tmp_path / "pkg" / f"m{i}.py").write_text(textwrap.dedent(src))
    return build_index(str(tmp_path))


def test_classic_style_tables_columns_fk_unique(tmp_path):
    schema = read_schema(_tree(tmp_path, CLASSIC))
    assert sorted(schema.tables) == ["tickets", "users"]
    u = schema.tables["users"].columns
    assert u["id"].primary_key and u["id"].not_null
    assert u["name"].not_null and not u["name"].unique
    assert u["email"].unique
    assert u["role"].check_in == ["admin", "member"]
    t = schema.tables["tickets"]
    assert t.columns["owner_id"].references == ("users", "id")
    assert t.columns["owner_id"].on_delete == "cascade"
    assert t.uniques == [("owner_id", "title")]


def test_mapped_column_style_and_bare_annotations(tmp_path):
    schema = read_schema(_tree(tmp_path, MAPPED))
    a = schema.tables["accounts"].columns
    assert a["id"].primary_key
    assert a["name"].not_null
    assert a["owner_id"].references == ("users", "id")


def test_sql_wins_precedence_and_relationships_skipped(tmp_path):
    ddl = 'CREATE TABLE users (id INTEGER PRIMARY KEY, nick TEXT);'
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m0.py").write_text(textwrap.dedent(CLASSIC))
    (tmp_path / "pkg" / "s0.sql").write_text(ddl)
    schema = read_schema(build_index(str(tmp_path)))
    assert sorted(schema.tables["users"].columns) == ["id", "nick"]
    assert "owner" not in schema.tables["tickets"].columns


def test_one_sites_name_table_and_columns(tmp_path):
    index = _tree(tmp_path, CLASSIC, READS)
    got = sorted((s.target, s.note) for s in index.of("lone-read"))
    assert ("users", "email") in got
    assert ("tickets", "owner_id,title") in got
    assert ("users", "name") in got


def test_one_without_a_model_or_columns_emits_no_site(tmp_path):
    src = '''\
    from sqlalchemy.orm import Session


    def amb(session: Session):
        return session.query(Something).filter_by(a=1).one()


    def disj(session: Session, a: int, b: int):
        from sqlalchemy import or_
        return session.query(User).filter(or_(User.a == a, User.b == b)).one()
    '''
    index = _tree(tmp_path, CLASSIC, src)
    assert index.of("lone-read") == []


def test_multi_column_assert_exists_and_single_is_stable(tmp_path):
    from deixon_engine.datamodel.model import generate
    dm = generate(_tree(tmp_path, CLASSIC, READS))
    assert "LoneUsersPerEmail" in dm.candidates
    multi = [n for n in dm.candidates if n.startswith("LoneTicketsPer")]
    assert multi == ["LoneTicketsPerOwnerId_Title"]
    text = dm.text
    i = text.index(multi[0])
    assert "all v0:" in text[i:] and "lone {" in text[i:]


def test_sqla_models_survive_the_facts_round_trip(tmp_path):
    from deixon_engine.facts.contract import dumps, from_python, loads
    index = _tree(tmp_path, CLASSIC)
    back = loads(dumps(from_python(index)))
    assert set(back.index.sqla_models) == set(index.sqla_models)
    m = back.index.sqla_models["pkg.m0.Ticket"]
    assert m.table == "tickets" and m.columns["owner_id"].references == ("users", "id")
