"""Regles de genre : masquer ou fusionner les genres parasites.

zimmporter recopie la categorie YouTube dans le genre : « Music »,
« Entertainment », « People & Blogs » se melent aux vrais genres. Une regle
les renomme, les fusionne dans un genre existant, ou les masque — et la
retirer rend le genre d'origine, sans rescanner.
"""

import importlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.config import get_settings
from app.db import Base, get_db
from app.models import Album, Artist, Track
from app.services import genres

ADRIEN = {"X-User-Name": "Adrien"}


@pytest.fixture
def base():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        artiste = Artist(name="Daft Punk")
        db.add(artiste)
        db.flush()
        for i, (titre, genre, pochette) in enumerate(
            [
                ("Homework", "Electronic", "h.jpg"),
                ("Discovery", "Music", "d.jpg"),
                ("Human After All", "Music", None),
                ("Alive", "Entertainment", "a.jpg"),
            ]
        ):
            album = Album(
                artist_id=artiste.id, source_title=titre, title=titre, cover_file=pochette
            )
            db.add(album)
            db.flush()
            db.add(
                Track(
                    album_id=album.id, artist_id=artiste.id,
                    source_title=f"{titre} 1", title=f"{titre} 1",
                    source_genre=genre, genre=genre,
                    object_key=f"k{i}", object_key_hash=f"h{i}", etag="e", size_bytes=1,
                )
            )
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


def _genres(client):
    reponse = client.get("/api/genres", headers=ADRIEN)
    assert reponse.status_code == 200, reponse.text
    return {g["name"]: g["album_count"] for g in reponse.json()}


def test_masquer_retire_le_genre_de_la_liste(client):
    assert client.put(
        "/api/admin/genres/rule", json={"source": "Entertainment", "target": None},
        headers=ADRIEN,
    ).status_code == 204
    assert _genres(client) == {"Electronic": 1, "Music": 2}


def test_fusionner_additionne_les_albums(client):
    client.put(
        "/api/admin/genres/rule", json={"source": "Music", "target": "Electronic"},
        headers=ADRIEN,
    )
    assert _genres(client) == {"Electronic": 3, "Entertainment": 1}
    # Le filtre par genre suit : les albums fusionnes sont bien « Electronic ».
    albums = client.get("/api/albums", params={"genre": "Electronic"}, headers=ADRIEN)
    assert {a["title"] for a in albums.json()["items"]} == {
        "Homework", "Discovery", "Human After All",
    }


def test_retirer_la_regle_rend_le_genre_d_origine(client):
    client.put(
        "/api/admin/genres/rule", json={"source": "Music", "target": None}, headers=ADRIEN
    )
    assert "Music" not in _genres(client)
    assert client.delete(
        "/api/admin/genres/rule", params={"source": "Music"}, headers=ADRIEN
    ).status_code == 204
    assert _genres(client)["Music"] == 2


def test_la_liste_d_administration_montre_les_genres_d_origine(client):
    client.put(
        "/api/admin/genres/rule", json={"source": "Music", "target": "Electronic"},
        headers=ADRIEN,
    )
    sources = client.get("/api/admin/genres", headers=ADRIEN).json()
    music = next(g for g in sources if g["name"] == "Music")
    assert music == {
        "name": "Music", "album_count": 2, "track_count": 2,
        "has_rule": True, "target": "Electronic",
    }
    homework = next(g for g in sources if g["name"] == "Electronic")
    assert homework["has_rule"] is False


def test_les_vignettes_ne_retiennent_que_les_albums_a_pochette(client):
    reponse = client.get("/api/genres", headers=ADRIEN).json()
    music = next(g for g in reponse if g["name"] == "Music")
    assert len(music["cover_album_ids"]) == 1


class TestChaines:
    """Renommer A en B puis B en C : les titres de A doivent finir en C, pas
    sous un B qui n'existe plus."""

    def test_la_cible_deja_redirigee_est_suivie(self, base):
        with base() as db:
            genres.set_rule(db, "Entertainment", "Divers")
            genres.set_rule(db, "Music", "Entertainment")
            assert genres.effective(db, "Music") == "Divers"

    def test_les_regles_amont_suivent(self, base):
        with base() as db:
            genres.set_rule(db, "Music", "Entertainment")
            genres.set_rule(db, "Entertainment", "Divers")
            assert genres.effective(db, "Music") == "Divers"
            db.commit()
            restants = {t.genre for t in db.query(Track)}
            assert restants == {"Electronic", "Divers"}

    def test_renommer_vers_soi_meme_retire_la_regle(self, base):
        with base() as db:
            genres.set_rule(db, "Music", "Pop")
            genres.set_rule(db, "Music", "Music")
            assert genres.effective(db, "Music") == "Music"

