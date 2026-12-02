"""Add the MCF 1.1.1 Nudity subcategory immodesty without relabeling data."""

from alembic import op

revision = "0043_mcf_immodesty"
down_revision = "0042_review_audio_padding"
branch_labels = None
depends_on = None

_TOKEN = "immodesty"
_FAMILY = "nudity"
# The taxonomy at 0042, in registry order, as written by 0041_mcf_1_1_1.
_PREVIOUS = {
    "commercial_content": "commercial advertBreak consumerism productPlacement",
    "discrimination": (
        "discrimination adultism antisemitism genderism homophobia misandry "
        "misogyny racism sexism supremacism transphobia xenophobia sizeism ableism ageism"
    ),
    "dispensable_scenes": "dispensable idiocy tedious other",
    "drugs": (
        "drugs alcohol antipsychotics cigarettes depressants gambling hallucinogens stimulants"
    ),
    "fear": (
        "fear accident acrophobia aliens arachnophobia astraphobia aviophobia "
        "chemophobia claustrophobia coulrophobia cynophobia death dentophobia "
        "emetophobia enochlophobia explosion fire gerascophobia ghosts grave "
        "hemophobia hylophobia melissophobia misophonia musophobia mysophobia "
        "nosocomephobia nyctophobia siderodromophobia thalassophobia vampires"
    ),
    "language": "language blasphemy nameCalling sexualDialogue swearing vulgarity innuendo",
    "nudity": "nudity bareButtocks exposedGenitalia fullNudity toplessness",
    "sex": (
        "sex adultery analSex coitus kissing masturbation objectification "
        "oralSex premaritalSex promiscuity prostitution sexualRape"
    ),
    "violence": (
        "violence choking crueltyToAnimals culturalViolence desecration "
        "emotionalViolence kicking massacre murder punching rape slapping "
        "slavery stabbing torture warfare weapons gore abuse"
    ),
}
_FINDING_TABLES = ("scan_findings", "review_filters")
_RULE_TABLES = (
    ("filter_selection_rules", "ck_filter_rules_subcategory_family"),
    ("user_filter_copy_rules", "ck_user_filter_copy_rules_subcategory_family"),
    ("user_filter_rule_overrides", "ck_user_filter_rule_overrides_subcategory_family"),
    ("user_filter_personal_rules", "ck_user_filter_personal_rules_subcategory_family"),
)


def _taxonomy(extended):
    return {
        family: tuple(tokens.split()) + ((_TOKEN,) if extended and family == _FAMILY else ())
        for family, tokens in _PREVIOUS.items()
    }


def _quoted(values):
    return ", ".join(f"'{value}'" for value in values)


def _replace_check(table, name, predicate):
    with op.batch_alter_table(table, recreate="always") as batch:
        batch.drop_constraint(name, type_="check")
        batch.create_check_constraint(name, predicate)


def _replace_checks(extended):
    families = " OR ".join(
        f"(category = '{family}' AND subcategory IN ({_quoted(tokens)}))"
        for family, tokens in _taxonomy(extended).items()
    )
    for table in _FINDING_TABLES:
        _replace_check(
            table,
            f"ck_{table}_classification_pair",
            "(category IS NULL AND subcategory IS NULL) OR "
            f"(category IS NOT NULL AND subcategory IS NOT NULL AND ({families}))",
        )
    for table, name in _RULE_TABLES:
        _replace_check(
            table, name, f"subcategory IS NULL OR (category IS NOT NULL AND ({families}))"
        )


def _extend_defaults(bind):
    """Append medium defaults without changing earlier positions or saved choices."""
    bind.exec_driver_sql(
        "INSERT INTO mcf_severity_defaults (settings_id, subcategory, position, severity) "
        "SELECT 1, ?, MAX(position) + 1, 'medium' FROM mcf_severity_defaults "
        "WHERE settings_id = 1",
        (_TOKEN,),
    )
    bind.exec_driver_sql(
        "INSERT INTO user_filter_copy_severities (user_id, subcategory, position, severity) "
        "SELECT user_id, ?, MAX(position) + 1, 'medium' "
        "FROM user_filter_copy_severities WHERE user_id NOT IN "
        "(SELECT user_id FROM user_filter_copy_severities WHERE subcategory = ?) "
        "GROUP BY user_id",
        (_TOKEN, _TOKEN),
    )


def _check_foreign_keys(bind):
    if bind.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("MCF migration found an invalid foreign key")


def _require_rebuild_connection(bind):
    if bind.exec_driver_sql("PRAGMA foreign_keys").scalar():
        raise RuntimeError("Rebuilding MCF tables requires the coordinated migration connection")


def upgrade():
    bind = op.get_bind()
    _require_rebuild_connection(bind)
    _extend_defaults(bind)
    _replace_checks(extended=True)
    _check_foreign_keys(bind)


def downgrade():
    """Revert unused defaults only. Immodesty classifications require restoring a backup."""
    bind = op.get_bind()
    _require_rebuild_connection(bind)
    used = f"subcategory = '{_TOKEN}'"
    classified = [*_FINDING_TABLES, *(table for table, _name in _RULE_TABLES)]
    checks = [(table, used) for table in classified]
    checks.extend(
        [
            ("mcf_severity_defaults", f"{used} AND severity <> 'medium'"),
            ("user_filter_copy_severities", f"{used} AND severity <> 'medium'"),
            ("user_filter_severity_overrides", used),
            ("user_filter_enforcements", f"kind = 'severity' AND target = '{_TOKEN}'"),
        ]
    )
    for table, predicate in checks:
        if bind.exec_driver_sql(f"SELECT 1 FROM {table} WHERE {predicate} LIMIT 1").first():
            raise RuntimeError("Restore a backup to downgrade a database using MCF immodesty")
    for table in ("mcf_severity_defaults", "user_filter_copy_severities"):
        bind.exec_driver_sql(f"DELETE FROM {table} WHERE {used}")
    _replace_checks(extended=False)
    _check_foreign_keys(bind)
