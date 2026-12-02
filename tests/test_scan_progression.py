"""La page Administration suit un scan : il lui faut savoir combien de
fichiers restent a lire, et voir le listage avancer sur un gros bucket."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import ScanRun
from app.services import scanner


@pytest.fixture
def base(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(scanner, "SessionLocal", Session)
    yield Session
    engine.dispose()


def test_le_nombre_de_fichiers_a_lire_est_publie(base, monkeypatch):
    objets = [
        {"key": f"Artiste/Album/{i:02d}.mp3", "etag": f"e{i}", "size": 1}
        for i in range(5)
    ] + [{"key": "Artiste/Album/cover.jpg", "etag": "c", "size": 1}]
    monkeypatch.setattr(scanner.s3, "iter_objects", lambda prefix: iter(objets))

    def _echoue(obj):
        raise OSError("hors ligne")

    monkeypatch.setattr(scanner, "_fetch_and_parse", _echoue)

    with base() as db:
        run_id = scanner.start_run(db).id
    scanner.run_scan(run_id)

    with base() as db:
        run = db.get(ScanRun, run_id)
        assert run.status == "completed"
        assert run.files_seen == 5
        assert run.files_to_index == 5
        assert run.files_failed == 5


def test_le_listage_publie_son_compteur_en_route(base, monkeypatch):
    """Sans commit pendant le listage, la page voyait 0 fichier vu jusqu'a la
    fin du listage, qui peut durer sur un bucket de dizaines de milliers
    d'objets."""
    monkeypatch.setattr(scanner, "LISTING_COMMIT_EVERY", 3)
    vus_en_route: list[int] = []

    def _objets(prefix):
        for i in range(7):
            with base() as autre:
                vus_en_route.append(
                    autre.scalar(ScanRun.__table__.select().with_only_columns(
                        ScanRun.files_seen
                    ))
                )
            yield {"key": f"a/{i}.mp3", "etag": "e", "size": 1}

    monkeypatch.setattr(scanner.s3, "iter_objects", _objets)
    monkeypatch.setattr(scanner, "_fetch_and_parse", lambda obj: (_ for _ in ()).throw(OSError()))

    with base() as db:
        run_id = scanner.start_run(db).id
    scanner.run_scan(run_id)
    assert max(vus_en_route) >= 3
