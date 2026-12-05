"""Add parent portal identity: users.phone_number, students.parent_phone, parent_students.

Revision ID: 20261205_16
Revises: 20261205_15
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20261205_16"
down_revision: Union[str, Sequence[str], None] = "20261205_15"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # PARENT accounts carry no password, so the column must accept NULL.
    with op.batch_alter_table("users") as batch:
        batch.alter_column("password_hash", existing_type=sa.Text(), nullable=True)
        batch.add_column(sa.Column("phone_number", sa.String(20), nullable=True))
    op.create_index("idx_users_phone_number", "users", ["phone_number"])
    op.create_index("idx_users_inst_phone", "users", ["institute_id", "phone_number"])

    with op.batch_alter_table("students") as batch:
        batch.add_column(sa.Column("parent_phone", sa.String(20), nullable=True))
    op.create_index("idx_students_parent_phone", "students", ["parent_phone"])

    op.create_table(
        "parent_students",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("parent_user_id", sa.Text, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", sa.Text, sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=False),
        sa.Column("institute_id", sa.Text, sa.ForeignKey("institutes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_index(
        "uq_parent_student",
        "parent_students",
        ["parent_user_id", "student_id"],
        unique=True,
    )
    op.create_index("idx_parent_students_parent", "parent_students", ["parent_user_id", "is_active"])
    op.create_index("idx_parent_students_student", "parent_students", ["student_id", "is_active"])


def downgrade() -> None:
    op.drop_index("idx_parent_students_student", table_name="parent_students")
    op.drop_index("idx_parent_students_parent", table_name="parent_students")
    op.drop_index("uq_parent_student", table_name="parent_students")
    op.drop_table("parent_students")

    op.drop_index("idx_students_parent_phone", table_name="students")
    with op.batch_alter_table("students") as batch:
        batch.drop_column("parent_phone")

    op.drop_index("idx_users_inst_phone", table_name="users")
    op.drop_index("idx_users_phone_number", table_name="users")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("phone_number")
        batch.alter_column("password_hash", existing_type=sa.Text(), nullable=False)
