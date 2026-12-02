"""regles de genre

Le genre lu dans les tags passe dans `tracks.source_genre` ; `tracks.genre`
devient le genre effectif, derive par les regles de `genre_rules` (renommer,
fusionner, masquer). Les deux valent la meme chose tant qu'aucune regle
n'existe.

Revision ID: d5e3f7a9b2c4
Revises: c4d2e6f8a1b3
Create Date: 2026-12-02

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd5e3f7a9b2c4'
down_revision: Union[str, Sequence[str], None] = 'c4d2e6f8a1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('tracks', sa.Column('source_genre', sa.String(length=100), nullable=True))
    op.execute('UPDATE tracks SET source_genre = genre')
    op.create_table(
        'genre_rules',
        sa.Column('source', sa.String(length=100), nullable=False),
        sa.Column('target', sa.String(length=100), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('source'),
    )


def downgrade() -> None:
    """Rend aux titres leur genre d'origine : sans les regles, le genre
    effectif n'aurait plus de sens."""
    op.execute('UPDATE tracks SET genre = source_genre')
    op.drop_table('genre_rules')
    op.drop_column('tracks', 'source_genre')
