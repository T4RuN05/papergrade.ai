"""Cascade student/user identity changes to denormalized tables and reconcile stale rows.

Revision ID: 20261210_22
Revises: 20261210_21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261210_22"
down_revision: Union[str, Sequence[str], None] = "20261210_21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION fn_cascade_student_identity()
            RETURNS TRIGGER AS $$
            BEGIN
                IF (NEW.full_name IS DISTINCT FROM OLD.full_name)
                   OR (NEW.roll_number IS DISTINCT FROM OLD.roll_number) THEN

                    UPDATE submissions
                    SET student_name = NEW.full_name,
                        roll_number = NEW.roll_number
                    WHERE student_id = NEW.id
                      AND (
                          student_name IS DISTINCT FROM NEW.full_name
                          OR roll_number IS DISTINCT FROM NEW.roll_number
                      );

                    IF NEW.user_id IS NOT NULL THEN
                        UPDATE users
                        SET full_name = NEW.full_name
                        WHERE id = NEW.user_id
                          AND full_name IS DISTINCT FROM NEW.full_name;

                        UPDATE technical_reports
                        SET user_name = NEW.full_name,
                            user_roll = NEW.roll_number
                        WHERE user_id = NEW.user_id
                          AND (
                              user_name IS DISTINCT FROM NEW.full_name
                              OR user_roll IS DISTINCT FROM NEW.roll_number
                          );
                    END IF;

                    UPDATE password_reset_requests
                    SET student_name = NEW.full_name,
                        roll_number = NEW.roll_number
                    WHERE (
                        roll_number = OLD.roll_number
                        OR (NEW.user_id IS NOT NULL AND user_id = NEW.user_id)
                    )
                      AND (
                          student_name IS DISTINCT FROM NEW.full_name
                          OR roll_number IS DISTINCT FROM NEW.roll_number
                      );
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
    )

    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_cascade_student_identity ON students;"))
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_cascade_student_identity
            AFTER UPDATE OF full_name, roll_number ON students
            FOR EACH ROW
            EXECUTE FUNCTION fn_cascade_student_identity();
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION fn_cascade_user_full_name()
            RETURNS TRIGGER AS $$
            BEGIN
                IF NEW.full_name IS DISTINCT FROM OLD.full_name THEN
                    UPDATE students
                    SET full_name = NEW.full_name
                    WHERE user_id = NEW.id
                      AND full_name IS DISTINCT FROM NEW.full_name;

                    UPDATE technical_reports
                    SET user_name = NEW.full_name
                    WHERE user_id = NEW.id
                      AND user_name IS DISTINCT FROM NEW.full_name;
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
    )

    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_cascade_user_full_name ON users;"))
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_cascade_user_full_name
            AFTER UPDATE OF full_name ON users
            FOR EACH ROW
            EXECUTE FUNCTION fn_cascade_user_full_name();
            """
        )
    )

    # Reconcile all existing stale rows in DB (e.g. Viven -> Vivin Doshi, Jayetta -> Jayeeta)
    op.execute(
        sa.text(
            """
            UPDATE submissions sub
            SET student_name = st.full_name,
                roll_number = st.roll_number
            FROM students st
            WHERE sub.student_id = st.id
              AND (
                  sub.student_name IS DISTINCT FROM st.full_name
                  OR sub.roll_number IS DISTINCT FROM st.roll_number
              );
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE users u
            SET full_name = st.full_name
            FROM students st
            WHERE st.user_id = u.id
              AND u.full_name IS DISTINCT FROM st.full_name;
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE password_reset_requests prr
            SET student_name = st.full_name
            FROM students st
            WHERE prr.roll_number = st.roll_number
              AND prr.student_name IS DISTINCT FROM st.full_name;
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE technical_reports tr
            SET user_name = u.full_name
            FROM users u
            WHERE tr.user_id = u.id
              AND tr.user_name IS DISTINCT FROM u.full_name;
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_cascade_user_full_name ON users;"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS fn_cascade_user_full_name();"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_cascade_student_identity ON students;"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS fn_cascade_student_identity();"))
