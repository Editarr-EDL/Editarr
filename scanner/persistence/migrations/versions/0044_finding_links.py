"""Link findings and review filters derived from one flagged clip."""

import sqlalchemy as sa
from alembic import op

revision = "0044_finding_links"
down_revision = "0043_mcf_immodesty"
branch_labels = None
depends_on = None

_TABLES = ("scan_findings", "review_filters")


def upgrade():
    for table in _TABLES:
        op.add_column(table, sa.Column("link_id", sa.String(), nullable=True))


def downgrade():
    bind = op.get_bind()
    if bind.exec_driver_sql(
        "SELECT 1 FROM scan_findings WHERE link_id IS NOT NULL UNION ALL "
        "SELECT 1 FROM review_filters WHERE link_id IS NOT NULL LIMIT 1"
    ).first():
        raise RuntimeError("Restore a backup to downgrade a database using linked findings")
    for table in reversed(_TABLES):
        op.drop_column(table, "link_id")
