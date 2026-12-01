"""Un titre long ne doit pas s'arreter quand le stockage coupe la connexion.

Avec `-re`, ffmpeg lit l'objet au rythme du morceau : la requete HTTP reste
ouverte des dizaines de minutes, et un stockage ou un proxy finit par la
couper. ffmpeg sortait alors en 0 avec un morceau tronque, et la file passait
au titre suivant. On rejoue la coupure avec un serveur qui raccroche tous les
`COUPURE` octets, en lancant la commande reelle de la sortie Snapcast.
"""

import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services.snapoutput import BYTES_PER_SECOND, _ffmpeg_command
from tests.conftest import ffmpeg_required

DUREE_S = 60
COUPURE = 200_000  # ~12 s de mp3 a 128 kbit/s : cinq coupures sur le morceau


@pytest.fixture
def serveur_qui_coupe(tmp_path):
    fichier = tmp_path / "long.mp3"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={DUREE_S}",
            "-b:a", "128k", str(fichier),
        ],
        check=True,
    )
    contenu = fichier.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            debut = 0
            plage = re.match(r"bytes=(\d+)-", self.headers.get("Range", ""))
            if plage:
                debut = int(plage.group(1))
            self.send_response(206 if plage else 200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(contenu) - debut))
            if plage:
                self.send_header(
                    "Content-Range", f"bytes {debut}-{len(contenu) - 1}/{len(contenu)}"
                )
            self.end_headers()
            # Annonce tout le fichier, n'en envoie qu'un morceau, raccroche.
            self.wfile.write(contenu[debut : debut + COUPURE])
            self.close_connection = True

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{serveur.server_port}/long.mp3"
    serveur.shutdown()


@ffmpeg_required
def test_une_coupure_reprend_au_lieu_de_finir_le_titre(serveur_qui_coupe):
    # Sans `-re` : le test lirait sinon le morceau en temps reel.
    commande = [arg for arg in _ffmpeg_command(serveur_qui_coupe, 0.0) if arg != "-re"]
    sortie = subprocess.run(commande, capture_output=True, timeout=60, check=True).stdout
    assert len(sortie) / BYTES_PER_SECOND == pytest.approx(DUREE_S, abs=0.5)
