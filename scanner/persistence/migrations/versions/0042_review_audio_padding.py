"""Store review padding and record which saved cues have unpadded base times."""

import sqlalchemy as sa
from alembic import op

revision = "0042_review_audio_padding"
down_revision = "0041_mcf_1_1_1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("scans", sa.Column("audio_findings_unpadded", sa.Boolean()))
    op.add_column(
        "saved_reviews",
        sa.Column("audio_padding_seconds", sa.Float(), nullable=False, server_default="0"),
    )
    op.add_column(
        "review_filters",
        sa.Column("audio_padding_eligible", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade():
    bind = op.get_bind()
    if bind.exec_driver_sql(
        "SELECT 1 FROM scans WHERE audio_findings_unpadded IS NOT NULL UNION ALL "
        "SELECT 1 FROM saved_reviews WHERE audio_padding_seconds <> 0 UNION ALL "
        "SELECT 1 FROM review_filters WHERE audio_padding_eligible <> 0 LIMIT 1"
    ).first():
        raise RuntimeError("Restore a backup to downgrade a database using Review audio padding")
    op.drop_column("review_filters", "audio_padding_eligible")
    op.drop_column("saved_reviews", "audio_padding_seconds")
    op.drop_column("scans", "audio_findings_unpadded")
