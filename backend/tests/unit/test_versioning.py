import pytest

from app.errors import ConcurrentMutationError, NothingToUndoError, VersionNotFoundError
from app.ingestion.models import FileMeta
from app.versioning import replay, script_export
from app.versioning.events import effective_lineage


async def test_upload_creates_v0(seeded):
    vm, session, df = seeded
    assert session.current_version == 0
    assert vm.load_version(session).equals(df)


async def test_mutation_creates_new_version(seeded):
    vm, session, df = seeded
    event, out = await vm.apply_mutation(
        session, "drop_null_rows", {"column": "qiymet"}, "event.drop_null_rows", {}
    )
    assert event.version == 1
    assert session.current_version == 1
    assert out.height == 3
    # v0 unchanged
    assert vm.load_version(session, 0).height == 5


async def test_revert_appends_not_deletes(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})
    event, df = await vm.revert(session, 0)
    assert event.version == 2
    assert event.kind.value == "revert"
    assert df.height == 5
    assert len(vm.list_events(session.id)) == 3  # upload + mutation + revert


async def test_undo_returns_to_parent(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})
    await vm.undo(session)
    assert vm.load_version(session).height == 5
    # at the original state there is nothing earlier to undo to — no bounce
    with pytest.raises(NothingToUndoError):
        await vm.undo(session)


async def test_undo_walks_backward_through_history(seeded):
    """Repeated undo steps back v2 -> v1 -> v0 instead of bouncing between
    the last two states (undoing a revert must not redo the mutation)."""
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})  # v1: 3 rows
    await vm.apply_mutation(
        session, "select_columns", {"columns": ["mehsul"]}, "event.select_columns", {}
    )  # v2: 1 col
    await vm.undo(session)  # back to v1 state
    df = vm.load_version(session)
    assert df.height == 3 and df.width > 1
    await vm.undo(session)  # keeps walking back to v0 state
    assert vm.load_version(session).height == 5


async def test_revert_to_current_version_is_noop(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})  # v1
    n_events_before = len(vm.list_events(session.id))
    event, df = await vm.revert(session, 1)  # already at v1
    assert event.version == 1
    assert session.current_version == 1
    assert len(vm.list_events(session.id)) == n_events_before  # nothing new appended
    assert df.height == 3


async def test_repeated_identical_revert_is_noop(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})  # v1
    first_event, _ = await vm.revert(session, 0)  # v2: revert to v0
    assert first_event.version == 2
    second_event, df = await vm.revert(session, 0)  # repeat the same click
    assert second_event.version == 2  # reused, not a new v3
    assert session.current_version == 2
    assert len(vm.list_events(session.id)) == 3  # upload, mutation, single revert
    assert df.height == 5


async def test_different_revert_after_duplicate_still_works(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})  # v1
    await vm.revert(session, 0)  # v2
    await vm.revert(session, 0)  # no-op, still v2
    event, df = await vm.revert(session, 1)  # a genuinely different target
    assert event.version == 3
    assert df.height == 3
    assert len(vm.list_events(session.id)) == 4


async def test_revert_to_missing_version_404(seeded):
    vm, session, _ = seeded
    with pytest.raises(VersionNotFoundError):
        await vm.revert(session, 99)


async def test_stale_parent_conflict(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})
    with pytest.raises(ConcurrentMutationError):
        await vm.apply_mutation(
            session, "drop_duplicates", {}, "event.drop_duplicates", {}, expected_parent=0
        )


async def test_replay_integrity(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})
    await vm.apply_mutation(
        session, "rename_column", {"column": "mehsul", "new_name": "product"},
        "event.rename_column", {},
    )
    await vm.revert(session, 1)
    assert replay.verify_integrity(vm, session)


async def test_rebuild_after_snapshot_loss(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})
    # simulate GC of the current snapshot
    snaps = vm._snapshots(session.id)
    snaps._files.delete_snapshot(1)
    df = vm.load_version(session)
    assert df.height == 3


async def test_effective_lineage_resolves_reverts(seeded):
    vm, session, _ = seeded
    await vm.apply_mutation(session, "drop_null_rows", {}, "event.drop_null_rows", {})   # v1
    await vm.revert(session, 0)                                                          # v2
    await vm.apply_mutation(session, "drop_duplicates", {}, "event.drop_duplicates", {}) # v3
    lineage = effective_lineage(vm.list_events(session.id), session.current_version)
    assert [e.tool for e in lineage] == ["drop_duplicates"]  # revert wiped the first mutation


async def test_script_export_reproduces_current_version(seeded, registry, tmp_path):
    import subprocess
    import sys

    import polars as pl

    vm, session, df = seeded
    await vm.apply_mutation(session, "drop_null_rows", {"column": "qiymet"}, "event.drop_null_rows", {})
    await vm.apply_mutation(
        session, "filter_rows", {"column": "kateqoriya", "op": "==", "value": "Elektronika"},
        "event.filter_rows", {},
    )
    meta = FileMeta(filename="satislar.csv", size_bytes=1, format="csv", separator=",")
    script = script_export.generate(session, vm.list_events(session.id), meta, registry)

    workdir = tmp_path / "export"
    workdir.mkdir()
    df.write_csv(workdir / "satislar.csv")
    (workdir / "pipeline.py").write_text(script)
    result = subprocess.run(
        [sys.executable, "pipeline.py"], cwd=workdir, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    out = pl.read_csv(workdir / "satislar_clean.csv")
    current = vm.load_version(session)
    assert out.height == current.height
    assert out.columns == current.columns
