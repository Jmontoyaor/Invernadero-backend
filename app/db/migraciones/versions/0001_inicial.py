"""esquema inicial: devices, readings, thresholds, commands

Revision ID: 0001
Revises:
Create Date: 2026-11-26
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, server_default=""),
        sa.Column("zone", sa.String(120), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("last_seen", sa.DateTime, nullable=True),
        sa.Column("battery_mv", sa.Integer, nullable=True),
        sa.Column("rssi", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "thresholds",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id"), nullable=True),
        sa.Column("sensor", sa.String(32), nullable=False),
        sa.Column("min_value", sa.Float, nullable=True),
        sa.Column("max_value", sa.Float, nullable=True),
        sa.Column("hysteresis", sa.Float, nullable=False, server_default="0"),
        sa.Column("action_low", sa.String(80), nullable=True),
        sa.Column("action_high", sa.String(80), nullable=True),
        sa.Column("cooldown_s", sa.Integer, nullable=False, server_default="60"),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "readings",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id"), nullable=False),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("boot", sa.Integer, nullable=False, server_default="1"),
        sa.Column("ts", sa.DateTime, nullable=False),
        sa.Column("ts_device", sa.DateTime, nullable=True),
        sa.Column("ts_received", sa.DateTime, nullable=False),
        sa.Column("offset_s", sa.Float, nullable=True),
        sa.Column("sensor", sa.String(32), nullable=False),
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("unit", sa.String(16), nullable=False, server_default=""),
        sa.Column("out_of_order", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("is_synthetic", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("device_id", "seq", "boot", "sensor", name="uq_readings_device_seq_boot_sensor"),
    )
    op.create_index("ix_readings_device_sensor_ts", "readings", ["device_id", "sensor", "ts"])
    op.create_table(
        "commands",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("cmd_id", sa.Integer, nullable=False),
        sa.Column("device_id", sa.String(64), sa.ForeignKey("devices.id"), nullable=False),
        sa.Column("actuator", sa.String(48), nullable=False),
        sa.Column("value", sa.String(32), nullable=False),
        sa.Column("origin", sa.String(12), nullable=False),
        sa.Column("threshold_id", sa.Integer, sa.ForeignKey("thresholds.id"), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("sent_at", sa.DateTime, nullable=True),
        sa.Column("acked_at", sa.DateTime, nullable=True),
        sa.Column("detail", sa.String(200), nullable=True),
        sa.UniqueConstraint("device_id", "cmd_id", name="uq_commands_device_cmd"),
    )


def downgrade() -> None:
    op.drop_table("commands")
    op.drop_index("ix_readings_device_sensor_ts", table_name="readings")
    op.drop_table("readings")
    op.drop_table("thresholds")
    op.drop_table("devices")
