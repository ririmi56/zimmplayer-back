from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _as_utc(value: datetime) -> datetime:
    """Les colonnes DATETIME sont naives et stockees en UTC ; on le dit
    explicitement pour que le navigateur ne les prenne pas pour de l'heure locale."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


class ArtistOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    #: Albums et singles sont deux sorties distinctes : l'interface les separe.
    album_count: int = 0
    single_count: int = 0


class AlbumOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    year: int | None
    artist_id: int
    artist_name: str
    #: `album` ou `single` — un single est une sortie a part entiere.
    release_type: Literal["album", "single"]
    has_cover: bool
    track_count: int = 0
    genre: str | None = None
    # Champs corriges a la main, pour que l'interface puisse les signaler et
    # proposer de revenir a la valeur du tag.
    overrides: dict[str, Any] = {}


class TrackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    track_no: int | None
    disc_no: int | None
    duration_s: float | None
    format: str | None
    bitrate: int | None
    album_id: int
    album_title: str
    artist_id: int
    artist_name: str
    has_cover: bool
    genre: str | None = None
    # Les paroles ne sont pas embarquees ici : elles sont volumineuses et
    # servies a la demande par /api/tracks/{id}/lyrics.
    has_lyrics: bool = False
    #: Nombre d'ecoutes, toutes personnes confondues : un titre passe en
    #: session a trois en vaut trois. Zero se lit tel quel — c'est ce qui
    #: permet de reperer ce que personne n'ecoute.
    listen_count: int = 0
    overrides: dict[str, Any] = {}


class GenreOut(BaseModel):
    name: str
    album_count: int
    track_count: int
    #: Quelques albums du genre qui ont une pochette, pour la vignette.
    cover_album_ids: list[int] = []


class GenreSourceOut(BaseModel):
    """Un genre tel que lu dans les tags, et ce qu'en fait sa regle."""

    name: str
    album_count: int
    track_count: int
    #: Aucune regle : le genre s'affiche tel quel.
    has_rule: bool
    #: Genre affiche a la place ; None avec une regle = masque.
    target: str | None


class GenreRuleIn(BaseModel):
    source: str = Field(min_length=1, max_length=100)
    #: None masque le genre ; un autre nom le renomme ou le fusionne.
    target: str | None = Field(default=None, max_length=100)


class LyricsOut(BaseModel):
    track_id: int
    lyrics: str | None


class ArtistDetail(ArtistOut):
    albums: list[AlbumOut]
    # Pistes ou l'artiste intervient sans signer l'album (compilations) : sans
    # cela, sa page serait vide alors qu'il est bien present au catalogue.
    appears_on: list[TrackOut]
    #: Ses titres les plus ecoutes, tous comptes confondus. Vide tant que
    #: personne n'a rien ecoute de lui.
    top_tracks: list[TrackOut] = []


class AlbumDetail(AlbumOut):
    tracks: list[TrackOut]


class SearchResults(BaseModel):
    artists: list[ArtistOut]
    albums: list[AlbumOut]
    tracks: list[TrackOut]


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class TrackUpdate(BaseModel):
    """Champs editables d'une piste. Absent = inchange, null = correction retiree."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    track_no: int | None = Field(default=None, ge=0)
    disc_no: int | None = Field(default=None, ge=0)


class AlbumUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    year: int | None = Field(default=None, ge=1000, le=2999)


class ScanRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    started_at: UtcDatetime
    finished_at: UtcDatetime | None
    files_seen: int
    files_indexed: int
    files_removed: int
    files_failed: int
    #: Fichiers a lire une fois le bucket liste ; None tant qu'il se liste.
    files_to_index: int | None = None
    error: str | None


class ScanErrorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    object_key: str
    message: str
    created_at: UtcDatetime


class QueueItemOut(BaseModel):
    id: int
    position: int
    added_by: str
    added_at: UtcDatetime
    track: TrackOut


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_by: str
    created_at: UtcDatetime
    snapcast_stream_id: str | None
    item_count: int = 0
    #: Pour signaler d'un coup d'oeil, depuis la liste, celles qui jouent.
    is_playing: bool = False
    #: Titres restant a lire APRES le titre courant — la meme definition que
    #: le « N titres a suivre » de la page Lecture. Sans titre courant, toute
    #: la file est a suivre.
    upcoming_count: int = 0


class SessionDetail(SessionOut):
    items: list[QueueItemOut]
    current_item_id: int | None
    is_playing: bool
    # Position extrapolee au moment de la reponse : l'interface peut continuer
    # a la faire avancer localement entre deux interrogations.
    position_s: float
    # N'avance que sur un ordre explicite (play/pause/seek/next/previous), jamais
    # sur une simple interrogation : permet au front de distinguer les deux sans
    # resynchroniser un <audio> a chaque poll.
    command_seq: int


class SessionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class QueueAdd(BaseModel):
    """Ajout de pistes explicites et/ou de tous les titres d'un album."""

    track_ids: list[int] = []
    album_id: int | None = None
    #: Juste apres le titre en cours (« Lire ensuite ») plutot qu'a la fin.
    next: bool = False


class MoveItem(BaseModel):
    to_index: int = Field(ge=0)


class SeekRequest(BaseModel):
    position_s: float = Field(ge=0)


class AuthStatus(BaseModel):
    """Ce que l'interface doit savoir pour afficher, ou non, une connexion."""

    oidc_enabled: bool
    authenticated: bool
    subject: str
    name: str
    email: str
    groups: list[str]
    #: Photo chez le fournisseur. Vide s'il n'en donne pas : l'interface
    #: dessine alors un avatar a partir de l'initiale.
    picture: str
    role: str
    #: Nomme dans la configuration : son role ne se revoque pas a l'ecran.
    is_super_admin: bool


class UserOut(BaseModel):
    """Une personne deja connectee, telle que la page Administration l'affiche."""

    id: int
    subject: str
    name: str
    email: str
    is_admin: bool
    #: Nomme dans la configuration : sa bascule est desactivee a l'ecran.
    is_super_admin: bool
    last_seen_at: UtcDatetime
    #: Ce que la suppression emporterait : ses playlists partent avec lui.
    playlist_count: int = 0
    #: Ce qu'elle laisserait : les ecoutes sont detachees, jamais effacees.
    listen_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class AdminUpdate(BaseModel):
    is_admin: bool


class PersonOut(BaseModel):
    """Une personne connue, telle qu'un selecteur de partage l'affiche."""

    id: int
    name: str
    email: str


class PlaylistCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class PlaylistUpdate(BaseModel):
    """Modification partielle : un champ absent laisse la valeur en place."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    #: Vrai = visible et ecoutable par tout le monde, en consultation seule.
    is_public: bool | None = None


class PlaylistTracksAdd(BaseModel):
    """Des titres nommes un par un, ou tout un album."""

    track_ids: list[int] | None = None
    album_id: int | None = None


class PlaylistMove(BaseModel):
    #: Rang visé dans la playlist, borné par l'API.
    to_index: int = Field(ge=0)


class ShareUpdate(BaseModel):
    #: Faux = consultation seule ; vrai = peut aussi ajouter et retirer des titres.
    can_edit: bool = False


class PlaylistShareOut(BaseModel):
    user_id: int
    name: str
    can_edit: bool


class PlaylistItemOut(BaseModel):
    id: int
    track: TrackOut
    #: Qui a ajoute ce titre, sur une playlist partagee en ecriture.
    added_by: str | None


class PlaylistOut(BaseModel):
    id: int
    name: str
    owner_name: str
    is_owner: bool
    can_edit: bool
    is_public: bool
    track_count: int
    updated_at: UtcDatetime
    #: Jusqu'a quatre albums distincts, dans l'ordre de la playlist, pour la
    #: vignette en mosaique. Seuls ceux qui ont une pochette comptent.
    cover_album_ids: list[int] = []


class PlaylistDetail(PlaylistOut):
    items: list[PlaylistItemOut]
    #: Vide pour qui n'est pas proprietaire : lui seul gere les partages.
    shares: list[PlaylistShareOut]


class ListenReport(BaseModel):
    track_id: int
    #: Duree reellement ecoutee, telle que le navigateur l'a mesuree.
    seconds: float = Field(ge=0)


class FormatCount(BaseModel):
    label: str
    count: int


class CatalogueStats(BaseModel):
    tracks: int
    #: Albums complets et singles sont comptes separement.
    albums: int
    singles: int
    artists: int
    total_seconds: float
    total_bytes: int
    #: Un titre sans duree fausse le cumul sans qu'on le voie.
    tracks_without_duration: int
    formats: list[FormatCount]
    genres: list[FormatCount]


class ListeningStats(BaseModel):
    listens: int
    #: Comptees PAR PERSONNE : dans une session a trois, une heure en vaut trois.
    seconds: float
    distinct_tracks: int
    queue_additions: int


class TopTrack(BaseModel):
    track_id: int
    title: str
    artist_name: str
    listens: int


class TopArtist(BaseModel):
    artist_id: int
    name: str
    listens: int
    seconds: float
    distinct_tracks: int


class SessionStats(BaseModel):
    name: str
    listens: int
    seconds: float
    listeners: int
    last_listen_at: UtcDatetime | None
    #: Faux pour une session supprimee, dont l'historique survit par son nom.
    still_open: bool


class GlobalStats(BaseModel):
    catalogue: CatalogueStats
    listening: ListeningStats
    top_tracks: list[TopTrack]
    top_artists: list[TopArtist]
    sessions: list[SessionStats]


class UserStats(BaseModel):
    user_id: int
    name: str
    listens: int
    seconds: float
    queue_additions: int
    last_listen_at: UtcDatetime | None


class HomeOut(BaseModel):
    """Page d'accueil : de quoi reprendre, et de quoi decouvrir."""

    #: Mes dernieres ecoutes, l'album le plus recent d'abord.
    recently_played: list[AlbumOut]
    recently_added: list[AlbumOut]
    #: Ce qui tourne dans la maison ces trente derniers jours.
    most_played: list[AlbumOut]
    #: Ce que j'ai beaucoup ecoute, puis laisse de cote.
    forgotten: list[AlbumOut]
    #: Albums que personne n'a encore ecoutes, tires au hasard.
    discover: list[AlbumOut]


class ContinuationIn(BaseModel):
    """Demande de suite quand la file se termine."""

    #: Derniers titres joues, le plus recent en dernier : ils donnent le ton.
    seed_track_ids: list[int] = Field(min_length=1, max_length=50)
    #: Titres a ne pas reproposer (la file deja jouee).
    exclude_track_ids: list[int] = Field(default=[], max_length=5000)
    limit: int = Field(default=20, ge=1, le=100)
