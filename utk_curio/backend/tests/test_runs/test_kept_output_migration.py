"""The migrations of the outputs kept runs keep must agree with the model that
reads the table, as ``test_run_tables_migration.py`` holds the run tables to
theirs: the suite builds its schema with ``db.create_all()``, so a column
forgotten in a migration would fail only on a real deployment.

Seven revisions make the table what it is: ``d2e3f4a5b6c7`` created the one a
dashboard viewer's runs kept their outputs in, ``e3f4a5b6c7d8`` turns it into
the one every kept run keeps them in, with ``made_by``, starting empty,
``a5b6c7d8e9f0`` adds ``media_folders``, the folders of the viewers' steps
whose files an output's rows may name, ``b6c7d8e9f0a1`` adds ``replaced_at``,
when a later run of the same step replaced an output, ``e9f0a1b2c3d4`` adds
``made_from``, what made it, ``f0a1b2c3d4e5`` adds ``reads``, what the run
that made it had read, and ``a2b3c4d5e6f7`` empties it, as what was kept
before is in no account's folder.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import sqlalchemy as sa

VIEWERS = "d2e3f4a5b6c7"
KEPT = "e3f4a5b6c7d8"
MEDIA = "a5b6c7d8e9f0"
REPLACED = "b6c7d8e9f0a1"
MADE_FROM = "e9f0a1b2c3d4"
READS = "f0a1b2c3d4e5"
EMPTIED = "a2b3c4d5e6f7"
OLD_TABLE = "dashboard_step_output"
TABLE = "kept_step_output"
VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"


def _module(revision: str):
    path = next(VERSIONS.glob(f"{revision}_*.py"))
    spec = importlib.util.spec_from_file_location(f"_rev_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _run(revision: str, func: str, engine) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(_module(revision), func)()


def _migrated():
    engine = sa.create_engine("sqlite://")
    _run(VIEWERS, "upgrade", engine)
    _run(KEPT, "upgrade", engine)
    _run(MEDIA, "upgrade", engine)
    _run(REPLACED, "upgrade", engine)
    _run(MADE_FROM, "upgrade", engine)
    _run(READS, "upgrade", engine)
    _run(EMPTIED, "upgrade", engine)
    return engine


def _model():
    from utk_curio.backend.app.runs.models import KeptStepOutput

    return KeptStepOutput.__table__


def _columns(engine, table: str) -> dict:
    return {c["name"]: (str(c["type"]).upper(), bool(c["nullable"])) for c in sa.inspect(engine).get_columns(table)}


def test_each_follows_the_head_it_was_written_on():
    assert _module(VIEWERS).down_revision == "c1d2e3f4a5b6"
    assert _module(KEPT).down_revision == VIEWERS
    # The editors' table's revision was the head.
    assert _module(MEDIA).down_revision == "f4a5b6c7d8e9"
    assert _module(REPLACED).down_revision == MEDIA
    # The run steps' reads' revision was the head.
    assert _module(MADE_FROM).down_revision == "d8e9f0a1b2c3"
    assert _module(READS).down_revision == MADE_FROM
    assert _module(EMPTIED).down_revision == READS


def test_the_migrations_create_the_models_columns_types_and_nullability():
    engine = _migrated()
    migrated = {c["name"]: c for c in sa.inspect(engine).get_columns(TABLE)}
    assert set(migrated) == {c.name for c in _model().columns}
    mismatched = []
    for name, col in _model().columns.items():
        want = col.type.compile(engine.dialect).upper()
        got = str(migrated[name]["type"]).upper()
        if want != got:
            mismatched.append(f"{name}: model={want} migration={got}")
        if not col.primary_key and bool(col.nullable) != bool(migrated[name]["nullable"]):
            mismatched.append(f"{name}: nullable differs")
    assert not mismatched, "; ".join(mismatched)


def test_the_migrations_create_the_models_indexes():
    migrated = {ix["name"]: tuple(ix["column_names"]) for ix in sa.inspect(_migrated()).get_indexes(TABLE)}
    model = {ix.name: tuple(c.name for c in ix.columns) for ix in _model().indexes}
    assert migrated == model


def test_the_viewers_table_goes_and_the_kept_one_starts_empty():
    engine = sa.create_engine("sqlite://")
    _run(VIEWERS, "upgrade", engine)
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO dashboard_step_output (id, project_id, node_id, step_key, session_id, output, "
            "output_path, artifact_ids, size_bytes, created_at, used_at) VALUES ('e1', 'p1', 'n1', 'k', "
            "'dashboard-0123', '{}', 'a1', '[]', 0, '2026-10-24 00:00:00', '2026-10-24 00:00:00')"
        ))

    _run(KEPT, "upgrade", engine)

    tables = sa.inspect(engine).get_table_names()
    assert OLD_TABLE not in tables and TABLE in tables
    with engine.connect() as conn:
        assert conn.execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar() == 0


def test_the_media_folders_revision_keeps_every_entry():
    engine = sa.create_engine("sqlite://")
    _run(VIEWERS, "upgrade", engine)
    _run(KEPT, "upgrade", engine)
    with engine.begin() as conn:
        conn.execute(sa.text(
            f"INSERT INTO {TABLE} (id, project_id, node_id, step_key, session_id, output, output_path, "
            "artifact_ids, size_bytes, made_by, created_at, used_at) VALUES ('e1', 'p1', 'n1', 'k', "
            "'kept-0123', '{}', 'a1', '[]', 0, 'viewer', '2026-11-17 00:00:00', '2026-11-17 00:00:00')"
        ))

    _run(MEDIA, "upgrade", engine)

    assert _columns(engine, TABLE)["media_folders"] == ("TEXT", True)
    with engine.connect() as conn:
        assert conn.execute(sa.text(f"SELECT id, media_folders FROM {TABLE}")).all() == [("e1", None)]


def test_the_replaced_at_revision_keeps_every_entry_and_marks_none_replaced():
    engine = sa.create_engine("sqlite://")
    _run(VIEWERS, "upgrade", engine)
    _run(KEPT, "upgrade", engine)
    _run(MEDIA, "upgrade", engine)
    with engine.begin() as conn:
        conn.execute(sa.text(
            f"INSERT INTO {TABLE} (id, project_id, node_id, step_key, session_id, output, output_path, "
            "artifact_ids, size_bytes, made_by, media_folders, created_at, used_at) VALUES ('e1', 'p1', "
            "'n1', 'k', 'kept-0123', '{}', 'a1', '[]', 0, 'owner', NULL, '2026-11-23 00:00:00', "
            "'2026-11-23 00:00:00')"
        ))

    _run(REPLACED, "upgrade", engine)

    assert _columns(engine, TABLE)["replaced_at"] == ("DATETIME", True)
    with engine.connect() as conn:
        assert conn.execute(sa.text(f"SELECT id, replaced_at FROM {TABLE}")).all() == [("e1", None)]


def test_the_made_from_revision_keeps_every_entry_and_tells_what_made_none():
    engine = sa.create_engine("sqlite://")
    for revision in (VIEWERS, KEPT, MEDIA, REPLACED):
        _run(revision, "upgrade", engine)
    with engine.begin() as conn:
        conn.execute(sa.text(
            f"INSERT INTO {TABLE} (id, project_id, node_id, step_key, session_id, output, output_path, "
            "artifact_ids, size_bytes, made_by, created_at, used_at) VALUES ('e1', 'p1', 'n1', 'k', "
            "'kept-0123', '{}', 'a1', '[]', 0, 'owner', '2026-12-23 00:00:00', '2026-12-23 00:00:00')"
        ))

    _run(MADE_FROM, "upgrade", engine)

    assert _columns(engine, TABLE)["made_from"] == ("VARCHAR(64)", True)
    with engine.connect() as conn:
        assert conn.execute(sa.text(f"SELECT id, made_from FROM {TABLE}")).all() == [("e1", None)]


def test_the_reads_revision_keeps_every_entry_and_knows_what_none_had_read():
    engine = sa.create_engine("sqlite://")
    for revision in (VIEWERS, KEPT, MEDIA, REPLACED, MADE_FROM):
        _run(revision, "upgrade", engine)
    with engine.begin() as conn:
        conn.execute(sa.text(
            f"INSERT INTO {TABLE} (id, project_id, node_id, step_key, session_id, output, output_path, "
            "artifact_ids, size_bytes, made_by, made_from, created_at, used_at) VALUES ('e1', 'p1', 'n1', 'k', "
            "'kept-0123', '{}', 'a1', '[]', 0, 'account:2', 'm', '2026-12-24 00:00:00', '2026-12-24 00:00:00')"
        ))

    _run(READS, "upgrade", engine)

    assert _columns(engine, TABLE)["reads"] == ("TEXT", True)
    with engine.connect() as conn:
        assert conn.execute(sa.text(f"SELECT id, made_from, reads FROM {TABLE}")).all() == [("e1", "m", None)]


def test_no_entry_kept_before_the_accounts_folders_stays():
    """The table is as it was, with no row: a dataflow's owner's, an editor's
    and a viewer's go alike."""
    engine = sa.create_engine("sqlite://")
    for revision in (VIEWERS, KEPT, MEDIA, REPLACED, MADE_FROM, READS):
        _run(revision, "upgrade", engine)
    before = _columns(engine, TABLE)
    with engine.begin() as conn:
        for n, made_by in enumerate(("owner", "account:2", "viewer")):
            conn.execute(sa.text(
                f"INSERT INTO {TABLE} (id, project_id, node_id, step_key, session_id, output, output_path, "
                f"artifact_ids, size_bytes, made_by, created_at, used_at) VALUES ('e{n}', 'p1', 'n{n}', 'k', "
                f"'kept-0123', '{{}}', 'a{n}', '[]', 0, '{made_by}', '2026-12-24 00:00:00', '2026-12-24 00:00:00')"
            ))

    _run(EMPTIED, "upgrade", engine)

    assert _columns(engine, TABLE) == before
    with engine.connect() as conn:
        assert conn.execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar() == 0
