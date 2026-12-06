"""Create camera and camera event tables."""

from alembic import op
import sqlalchemy as sa

revision = "0001_camera_tables"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cameras",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("rtsp_url", sa.String(length=1024), nullable=False),
        sa.Column("sub_rtsp_url", sa.String(length=1024), nullable=True),
        sa.Column("target_width", sa.Integer(), nullable=True),
        sa.Column("target_height", sa.Integer(), nullable=True),
        sa.Column("target_fps", sa.Integer(), server_default="25", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("no_frame_timeout_sec", sa.Float(), server_default="5", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "camera_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("retry_attempt", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_camera_events_camera_id_created_at",
        "camera_events",
        ["camera_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_camera_events_camera_id_created_at", table_name="camera_events")
    op.drop_table("camera_events")
    op.drop_table("cameras")
