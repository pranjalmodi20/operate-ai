"""Require proof of mailbox access for invitation bootstrap."""

from alembic import op

revision = "0004_secure_invitation_bootstrap"
down_revision = "0003_organizations"
branch_labels = None
depends_on = None

RECIPIENT = (
    "NULLIF(current_setting('operate.actor_id', true), '')::uuid IS NOT NULL "
    "AND NULLIF(current_setting('operate.organization_id', true), '')::uuid IS NULL "
    "AND email = NULLIF(current_setting('operate.actor_email', true), '') "
    "AND status = 'pending' AND expires_at > now()"
)


def upgrade() -> None:
    op.execute(
        "ALTER POLICY own_invitations ON organization_invitations USING ("
        f"{RECIPIENT} AND (current_setting('operate.actor_email_verified', true) = 'true' "
        "OR token_digest = NULLIF(current_setting('operate.invitation_digest', true), '')))"
    )


def downgrade() -> None:
    op.execute(f"ALTER POLICY own_invitations ON organization_invitations USING ({RECIPIENT})")
