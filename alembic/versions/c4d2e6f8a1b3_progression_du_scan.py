"""progression du scan

Nombre de fichiers a lire, connu une fois le bucket liste : la page
Administration en tire une barre de progression.

Revision ID: c4d2e6f8a1b3
Revises: b3f1c2d4e5a6
Create Date: 2026-12-02

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4d2e6f8a1b3'
down_revision: Union[str, Sequence[str], None] = 'b3f1c2d4e5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('scan_runs', sa.Column('files_to_index', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('scan_runs', 'files_to_index')
