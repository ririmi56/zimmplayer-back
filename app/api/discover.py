"""Accueil et lecture continue : ce que l'application propose d'elle-meme.

Rien ici n'est stocke : tout se deduit des ecoutes, des ajouts au catalogue et
des genres. Un catalogue sans ecoute donne un accueil fait des derniers ajouts
et d'albums a decouvrir, ce qui reste utile des le premier jour.
"""

from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.catalog import _ALBUM_SELECT, _TRACK_SELECT, _album_out, _track_out
from app.auth import CurrentUser, user_row
from app.db import get_db
from app.models import Album, Listen, Track, utcnow
from app.schemas import AlbumOut, ContinuationIn, HomeOut, TrackOut

router = APIRouter(prefix="/api", tags=["decouverte"])

#: Albums par rangee de l'accueil : deux lignes d'un ecran large.
ROW = 12
#: « Les plus ecoutes » regarde ce mois-ci, pas depuis toujours : sinon la
#: rangee ne bougerait plus jamais.
MOST_PLAYED_DAYS = 30
#: Un album « oublie » a ete ecoute au moins tant de fois...
FORGOTTEN_MIN_LISTENS = 3
#: ... mais plus depuis tant de jours.
FORGOTTEN_DAYS = 60


def _random(db: Session):
    """RAND() pour MariaDB, RANDOM() pour SQLite (les tests)."""
    return func.random() if db.get_bind().dialect.name == "sqlite" else func.rand()


def _albums(db: Session, ids: list[int]) -> list[AlbumOut]:
    """Albums dans l'ordre des identifiants donnes."""
    if not ids:
        return []
    rows = db.execute(_ALBUM_SELECT.where(Album.id.in_(ids))).all()
    par_id = {row[0].id: _album_out(*row) for row in rows}
    return [par_id[i] for i in ids if i in par_id]


@router.get("/home", response_model=HomeOut)
def home(user: CurrentUser, db: Session = Depends(get_db)) -> HomeOut:
    moi = user_row(db, user)
    maintenant = utcnow()

    # Recents = depuis moins de FORGOTTEN_DAYS : au-dela, l'album releve
    # d'« A redecouvrir », et le montrer dans les deux rangees ferait doublon.
    recents = db.execute(
        select(Track.album_id)
        .join(Listen, Listen.track_id == Track.id)
        .where(
            Listen.user_id == moi.id,
            Listen.listened_at >= maintenant - timedelta(days=FORGOTTEN_DAYS),
        )
        .group_by(Track.album_id)
        .order_by(func.max(Listen.listened_at).desc())
        .limit(ROW)
    ).scalars().all()

    ajouts = db.execute(
        select(Album.id).order_by(Album.created_at.desc(), Album.id.desc()).limit(ROW)
    ).scalars().all()

    ecoutes = func.count(Listen.id)
    populaires = db.execute(
        select(Track.album_id)
        .join(Listen, Listen.track_id == Track.id)
        .where(Listen.listened_at >= maintenant - timedelta(days=MOST_PLAYED_DAYS))
        .group_by(Track.album_id)
        .order_by(ecoutes.desc(), Track.album_id)
        .limit(ROW)
    ).scalars().all()

    oublies = db.execute(
        select(Track.album_id)
        .join(Listen, Listen.track_id == Track.id)
        .where(Listen.user_id == moi.id)
        .group_by(Track.album_id)
        .having(
            ecoutes >= FORGOTTEN_MIN_LISTENS,
            func.max(Listen.listened_at) < maintenant - timedelta(days=FORGOTTEN_DAYS),
        )
        .order_by(ecoutes.desc(), Track.album_id)
        .limit(ROW)
    ).scalars().all()

    jamais = db.execute(
        select(Album.id)
        .where(
            ~Album.id.in_(
                select(Track.album_id).join(Listen, Listen.track_id == Track.id)
            )
        )
        .order_by(_random(db))
        .limit(ROW)
    ).scalars().all()

    return HomeOut(
        recently_played=_albums(db, list(recents)),
        recently_added=_albums(db, list(ajouts)),
        most_played=_albums(db, list(populaires)),
        forgotten=_albums(db, list(oublies)),
        discover=_albums(db, list(jamais)),
    )


@router.post("/continuation", response_model=list[TrackOut])
def continuation(
    body: ContinuationIn, user: CurrentUser, db: Session = Depends(get_db)
) -> list[TrackOut]:
    """Titres pour prolonger une file qui se termine.

    Dans l'esprit des derniers titres joues : d'abord les memes artistes,
    puis les memes genres, et le reste du catalogue seulement si cela ne
    suffit pas. Tire au hasard dans chaque cercle, pour ne pas rejouer la
    discographie dans l'ordre.
    """
    graines = db.execute(
        select(Track.artist_id, Album.artist_id, Track.genre)
        .join(Album, Album.id == Track.album_id)
        .where(Track.id.in_(body.seed_track_ids))
    ).all()
    artistes = {a for a, _, _ in graines} | {a for _, a, _ in graines}
    genres = {g for _, _, g in graines if g}
    exclus = set(body.exclude_track_ids) | set(body.seed_track_ids)

    choisis: list[int] = []

    def tirer(condition, combien: int) -> None:
        if combien <= 0:
            return
        stmt = select(Track.id).join(Album, Album.id == Track.album_id)
        if condition is not None:
            stmt = stmt.where(condition)
        deja = exclus | set(choisis)
        if deja:
            stmt = stmt.where(Track.id.not_in(deja))
        choisis.extend(db.scalars(stmt.order_by(_random(db)).limit(combien)))

    # Moitie memes artistes, le reste memes genres : une file qui ne
    # proposerait que l'artiste en cours tournerait vite en rond.
    if artistes:
        tirer(
            Track.artist_id.in_(artistes) | Album.artist_id.in_(artistes),
            body.limit // 2,
        )
    if genres:
        tirer(Track.genre.in_(genres), body.limit - len(choisis))
    tirer(None, body.limit - len(choisis))

    rows = db.execute(_TRACK_SELECT.where(Track.id.in_(choisis))).all()
    par_id = {row[0].id: _track_out(*row) for row in rows}
    return [par_id[i] for i in choisis if i in par_id]
