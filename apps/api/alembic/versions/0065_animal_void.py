"""Deleting an animal that was entered by mistake (void) and restoring it.

Revision ID: 0065
Revises: 0064

The feature needs no new table or column: a voided animal is an ordinary animals row with status 'voided', its
original number is kept on a timeline event, and the permission is the existing `livestock.delete`. The database
changes are:

  * ck_animals_valid_status (set in 0029) is widened to also allow 'voided'.

  * uq_fin_tx_animal_void / uq_fin_tx_animal_restore: the finance row that offsets an animal's acquisition cost (and the
    one that puts it back on a restore) can exist at most once per void. The key is the id of the void's timeline
    event, so an animal can be voided, restored and voided again, each time with its own pair of rows.

Nothing existing is modified except the widened check. Downgrade drops the two indexes (ledger rows already written
stay, as the ledger is append-only) and narrows the check again; animals still voided at that moment are first marked
'archived' (also hidden from the herd) because the old constraint would reject 'voided'.
"""
from alembic import op

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


_OLD = "'active','for_sale','reserved','sold','transferred','deceased','missing','quarantined','archived','culled'"
_NEW = _OLD + ",'voided'"


def upgrade() -> None:
    op.drop_constraint("valid_status", "animals", type_="check")
    op.create_check_constraint("valid_status", "animals", f"status in ({_NEW})")
    for ref, name in (("animal_void", "uq_fin_tx_animal_void"), ("animal_restore", "uq_fin_tx_animal_restore")):
        op.execute(f"""
            DO $$ BEGIN
              IF NOT EXISTS (SELECT 1 FROM finance_transactions WHERE reference_type = '{ref}'
                             GROUP BY organization_id, reference_id HAVING count(*) > 1) THEN
                CREATE UNIQUE INDEX IF NOT EXISTS {name}
                  ON finance_transactions (organization_id, reference_id) WHERE reference_type = '{ref}';
              END IF;
            END $$;
        """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_fin_tx_animal_restore;")
    op.execute("DROP INDEX IF EXISTS uq_fin_tx_animal_void;")
    op.execute("UPDATE animals SET status = 'archived' WHERE status = 'voided'")
    op.drop_constraint("valid_status", "animals", type_="check")
    op.create_check_constraint("valid_status", "animals", f"status in ({_OLD})")
