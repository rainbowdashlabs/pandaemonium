"""Card names searchable folded: lower case, umlauts and accents as base letters

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-17
"""
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

ACCENTED = "äöüÄÖÜàáâãåÀÁÂÃÅèéêëÈÉÊËìíîïÌÍÎÏòóôõøÒÓÔÕØùúûÙÚÛñÑçÇ"
PLAIN = "aouaouaaaaaaaaaaeeeeeeeeiiiiiiiioooooooooouuuuuunncc"


def upgrade() -> None:
    op.execute(f"""
        CREATE FUNCTION fold_name(name text) RETURNS text
        LANGUAGE sql IMMUTABLE PARALLEL SAFE RETURNS NULL ON NULL INPUT
        RETURN replace(replace(replace(translate(replace(lower(name), 'ß', 'ss'), '{ACCENTED}', '{PLAIN}'),
                                       'ae', 'a'), 'oe', 'o'), 'ue', 'u')
    """)
    op.execute("CREATE INDEX ix_card_name_folded_trgm ON card USING gin (fold_name(name) gin_trgm_ops)")
    op.execute("CREATE INDEX ix_printing_printed_name_folded_trgm ON printing "
               "USING gin (fold_name(printed_name) gin_trgm_ops)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_printing_printed_name_folded_trgm")
    op.execute("DROP INDEX ix_card_name_folded_trgm")
    op.execute("DROP FUNCTION fold_name(text)")
