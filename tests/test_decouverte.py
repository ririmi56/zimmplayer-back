"""Accueil, lecture continue et page artiste : ce que l'application propose
d'elle-meme a partir des ecoutes et du catalogue."""

import importlib
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.config import get_settings
from app.db import Base, get_db
from app.models import Album, Artist, Listen, Track, User, utcnow

ADRIEN = {"X-User-Name": "Adrien"}


@pytest.fixture
def base():
    """Trois artistes : deux de rock, un de jazz, deux titres par album."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(User(subject="Adrien", name="Adrien", email=""))
        db.add(User(subject="Zoe", name="Zoe", email=""))
        n = 0
        for nom, genre, albums in [
            ("Muse", "Rock", [("Absolution", 2003), ("Origin", 2001)]),
            ("Placebo", "Rock", [("Meds", 2006)]),
            ("Coltrane", "Jazz", [("Blue Train", 1957), ("Ballads", 1962)]),
        ]:
            artiste = Artist(name=nom)
            db.add(artiste)
            db.flush()
            for titre, annee in albums:
                album = Album(
                    artist_id=artiste.id, source_title=titre, title=titre, year=annee
                )
                db.add(album)
                db.flush()
                for t in (1, 2):
                    n += 1
                    db.add(Track(
                        album_id=album.id, artist_id=artiste.id, track_no=t,
                        source_title=f"{titre} {t}", title=f"{titre} {t}",
                        source_genre=genre, genre=genre,
                        object_key=f"k{n}", object_key_hash=f"h{n}",
                        etag="e", size_bytes=1,
                    ))
        db.commit()
    yield Session
    engine.dispose()


@pytest.fixture
def client(base, monkeypatch):
    monkeypatch.setenv("OIDC_ENABLED", "false")
    get_settings.cache_clear()
    import app.main

    importlib.reload(app.main)
    application = app.main.app

    def _db():
        with base() as session:
            yield session

    application.dependency_overrides[get_db] = _db
    yield TestClient(application)
    application.dependency_overrides.clear()
    get_settings.cache_clear()


def ecouter(base, qui, titre, fois=1, il_y_a_jours=0):
    with base() as db:
        user = db.query(User).filter_by(name=qui).one()
        piste = db.query(Track).filter_by(title=titre).one()
        for _ in range(fois):
            db.add(Listen(
                user_id=user.id, track_id=piste.id, seconds=200,
                listened_at=utcnow() - timedelta(days=il_y_a_jours),
            ))
        db.commit()


def titres(albums):
    return [a["title"] for a in albums]


class TestAccueil:
    def test_catalogue_sans_ecoute(self, client):
        accueil = client.get("/api/home", headers=ADRIEN).json()
        assert accueil["recently_played"] == []
        assert accueil["most_played"] == []
        assert accueil["forgotten"] == []
        assert len(accueil["recently_added"]) == 5
        assert sorted(titres(accueil["discover"])) == sorted(
            ["Absolution", "Origin", "Meds", "Blue Train", "Ballads"]
        )

    def test_mes_ecoutes_recentes_d_abord(self, client, base):
        ecouter(base, "Adrien", "Meds 1", il_y_a_jours=2)
        ecouter(base, "Adrien", "Origin 2", il_y_a_jours=1)
        ecouter(base, "Zoe", "Ballads 1")
        accueil = client.get("/api/home", headers=ADRIEN).json()
        assert titres(accueil["recently_played"]) == ["Origin", "Meds"]
        # La maison, elle, compte tout le monde.
        assert set(titres(accueil["most_played"])) == {"Origin", "Meds", "Ballads"}
        # Ecoute par quelqu'un : plus « a decouvrir ».
        assert "Ballads" not in titres(accueil["discover"])

    def test_les_plus_ecoutes_ne_regardent_que_ce_mois(self, client, base):
        ecouter(base, "Adrien", "Meds 1", fois=5, il_y_a_jours=90)
        ecouter(base, "Adrien", "Origin 1", fois=1)
        accueil = client.get("/api/home", headers=ADRIEN).json()
        assert titres(accueil["most_played"]) == ["Origin"]

    def test_un_album_oublie(self, client, base):
        ecouter(base, "Adrien", "Meds 1", fois=4, il_y_a_jours=100)
        ecouter(base, "Adrien", "Origin 1", fois=4, il_y_a_jours=3)
        ecouter(base, "Adrien", "Ballads 1", fois=1, il_y_a_jours=100)
        accueil = client.get("/api/home", headers=ADRIEN).json()
        # Origin est encore ecoute, Ballads ne l'a pas ete assez.
        assert titres(accueil["forgotten"]) == ["Meds"]
        # Oublie n'est pas recent : pas de doublon entre les deux rangees.
        assert titres(accueil["recently_played"]) == ["Origin"]


class TestLectureContinue:
    def _suite(self, client, **body):
        reponse = client.post("/api/continuation", json=body, headers=ADRIEN)
        assert reponse.status_code == 200, reponse.text
        return [t["title"] for t in reponse.json()]

    def test_meme_artiste_puis_meme_genre(self, client):
        suite = self._suite(client, seed_track_ids=[1], limit=4)
        assert len(suite) == 4
        # La moitie chez Muse, le reste dans le rock : jamais de jazz tant
        # que le rock suffit.
        assert sum(t.startswith(("Absolution", "Origin")) for t in suite) >= 2
        assert not any(t.startswith(("Blue Train", "Ballads")) for t in suite)

    def test_ni_la_graine_ni_les_exclus(self, client):
        suite = self._suite(
            client, seed_track_ids=[1], exclude_track_ids=[2, 3], limit=50
        )
        assert "Absolution 1" not in suite
        assert "Absolution 2" not in suite and "Origin 1" not in suite
        assert len(suite) == len(set(suite)) == 7

    def test_le_reste_du_catalogue_complete(self, client):
        suite = self._suite(client, seed_track_ids=[7], limit=50)
        assert len(suite) == 9


class TestPageArtiste:
    def test_les_plus_ecoutes(self, client, base):
        ecouter(base, "Adrien", "Origin 2", fois=3)
        ecouter(base, "Zoe", "Absolution 1", fois=1)
        detail = client.get("/api/artists/1", headers=ADRIEN).json()
        assert [t["title"] for t in detail["top_tracks"]] == ["Origin 2", "Absolution 1"]
        assert detail["top_tracks"][0]["listen_count"] == 3

    def test_sans_ecoute_pas_de_classement(self, client):
        assert client.get("/api/artists/1", headers=ADRIEN).json()["top_tracks"] == []

    def test_tout_lire_suit_la_discographie(self, client):
        pistes = client.get("/api/artists/1/tracks", headers=ADRIEN).json()
        assert [t["title"] for t in pistes] == [
            "Origin 1", "Origin 2", "Absolution 1", "Absolution 2",
        ]

    def test_artiste_inconnu(self, client):
        assert client.get("/api/artists/99/tracks", headers=ADRIEN).status_code == 404
