"""Compare persisted filter settings across schema revisions."""

from scanner.models import MCF_1_1_1_CATEGORIES

_COPIES = ("user_filter_copy_rules", "user_filter_copy_severities")
FILTER_MODE_TABLES = ("user_filter_preferences", *_COPIES)


def drop_filter_migration_additions(upgraded: dict, original: dict) -> None:
    """Remove verified filter-setting additions when comparing older database snapshots.

    0031 gives every account a mode and each copy-mode account without a copy a
    copy of the instance defaults (`test_explicit_filter_modes_migration`). Earlier
    rows keep their revisions, and no earlier copy row changes. 0041 and 0043
    append medium severity defaults and copy severities for new MCF categories.
    """

    preferences = upgraded["user_filter_preferences"]
    assert sorted(row[0] for row in preferences) == sorted(row[0] for row in upgraded["users"])
    assert {row[1] for row in preferences} <= {"live", "copy"}
    kept = {row[0]: row[2:4] for row in original.get("user_filter_preferences", [])}
    assert {row[0]: row[2:4] for row in preferences if row[0] in kept} == kept
    for table in _COPIES:
        assert set(original.get(table, [])) <= set(upgraded[table])
    for table in FILTER_MODE_TABLES:
        upgraded[table] = original.get(table, [])
    upgraded["mcf_severity_defaults"] = instance_severities_at_source(
        upgraded["mcf_severity_defaults"], original["mcf_severity_defaults"],
    )


def instance_severities_at_source(rows: list[tuple], source: list[tuple]) -> list[tuple]:
    """Verify and exclude the MCF 1.1.1 defaults appended after the source revision."""
    present = {row[1] for row in source}
    kept = [row for row in rows if row[1] in present]
    _verify_appended(rows, kept, MCF_1_1_1_CATEGORIES - present)
    return kept


def legacy_instance_severities(rows: list[tuple]) -> list[tuple]:
    """Verify and exclude every appended MCF 1.1.1 instance default row."""
    legacy = [row for row in rows if row[1] not in MCF_1_1_1_CATEGORIES]
    _verify_appended(rows, legacy, MCF_1_1_1_CATEGORIES)
    return legacy


def _verify_appended(rows: list[tuple], kept: list[tuple], expected: set[str]) -> None:
    additions = sorted(set(rows) - set(kept), key=lambda row: row[2])
    assert {row[1] for row in additions} == expected
    assert [row[2] for row in additions] == list(range(len(kept), len(rows)))
    assert all(row[0] == 1 and row[3] == "medium" for row in additions)
