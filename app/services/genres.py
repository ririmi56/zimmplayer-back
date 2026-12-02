"""Regles de genre : renommer, fusionner ou masquer un genre lu dans les tags.

Le genre source reste dans `Track.source_genre` ; `Track.genre` porte le
genre effectif. Une regle s'applique donc par un UPDATE, et la retirer
restaure la valeur d'origine sans rescanner le bucket.
"""

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import GenreRule, Track, utcnow


def effective(db: Session, source: str | None) -> str | None:
    """Genre a afficher pour un genre lu dans les tags."""
    if source is None:
        return None
    rule = db.get(GenreRule, source)
    return source if rule is None else rule.target


def _apply(db: Session, source: str, target: str | None) -> None:
    db.execute(
        update(Track).where(Track.source_genre == source).values(genre=target),
        execution_options={"synchronize_session": False},
    )


def set_rule(db: Session, source: str, target: str | None) -> None:
    """Redirige `source` vers `target`, ou le masque si `target` est None.

    Les chaines sont resolues ici, une fois pour toutes : si `target` est
    lui-meme redirige, on pointe sur sa destination finale, et les regles qui
    visaient `source` suivent. Sans cela, renommer A en B puis B en C
    laisserait les titres de A sous un genre B qui n'existe plus.
    """
    if target is not None:
        target = target.strip()[:100] or None
    if target is not None:
        suivante = db.get(GenreRule, target)
        if suivante is not None and suivante.source != source:
            target = suivante.target
    if target == source:
        return delete_rule(db, source)

    rule = db.get(GenreRule, source)
    if rule is None:
        rule = GenreRule(source=source)
        db.add(rule)
    rule.target = target
    rule.updated_at = utcnow()
    _apply(db, source, target)

    for amont in db.scalars(select(GenreRule).where(GenreRule.target == source)):
        amont.target = target
        _apply(db, amont.source, target)
    db.flush()


def delete_rule(db: Session, source: str) -> None:
    rule = db.get(GenreRule, source)
    if rule is not None:
        db.delete(rule)
    _apply(db, source, source)
    db.flush()


def source_genres(db: Session) -> list[tuple[str, int, int, GenreRule | None]]:
    """Genres tels que lus dans les tags, avec leur volume et leur regle."""
    rows = db.execute(
        select(
            Track.source_genre,
            func.count(func.distinct(Track.album_id)),
            func.count(Track.id),
        )
        .where(Track.source_genre.is_not(None))
        .group_by(Track.source_genre)
        .order_by(Track.source_genre)
    ).all()
    rules = {rule.source: rule for rule in db.scalars(select(GenreRule))}
    return [(name, albums, tracks, rules.get(name)) for name, albums, tracks in rows]
