"""Add event ordering and severity indexes."""

from alembic import op

revision = "0002_event_indexes"
down_revision = "0001_camera_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_camera_events_created_at_id",
        "camera_events",
        ["created_at", "id"],
    )
    op.create_index(
        "ix_camera_events_severity_created_at",
        "camera_events",
        ["severity", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_camera_events_severity_created_at", table_name="camera_events")
    op.drop_index("ix_camera_events_created_at_id", table_name="camera_events")
