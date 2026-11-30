"""Automatic provider associations for Community submission previews."""

import pytest
from pydantic import TypeAdapter

from scanner.db import CommunityOperationRow, MediaItemRow
from scanner.integrations.community import find_targets
from scanner.integrations.community.donation_sources import SourceRef
from scanner.integrations.community.transport import CommunityFailure
from scanner.integrations.jellyfin import JellyfinError
from scanner.modeling.media_identity import MediaIdentity, normalize_jellyfin
from scanner.modeling.model_catalog import JellyfinMediaItem
from tests.test_community_submission_sharing import MOVIE, THEATRICAL, prepare
from tests.test_community_submission_sharing import sharing as sharing


def _catalog_metadata(monkeypatch, item, *, server_id="s" * 32):
    requests = []
    monkeypatch.setattr(find_targets, "get_jellyfin_credentials", lambda _db: (server_id, "key"))

    class Jellyfin:
        def __init__(self, *_credentials):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def item(self, item_id):
            requests.append(item_id)
            if isinstance(item, JellyfinError):
                raise item
            return item

    monkeypatch.setattr(find_targets, "JellyfinClient", Jellyfin)
    return requests


@pytest.fixture
def jellyfin_movie():
    return JellyfinMediaItem(
        id="j" * 32,
        item_type="Movie",
        name="Planes, Trains and Automobiles",
        year=1987,
        media_identity=normalize_jellyfin(
            {
                "Type": "Movie",
                "ProviderIds": {"Tmdb": "2609", "Tvdb": "1771"},
            }
        ),
    )


def _default_preview(service):
    return service.prepare(
        SourceRef("scan", "scan"),
        owner="session-a",
        name="Public name",
        media=None,
        version_choice=THEATRICAL,
    )["preview"]["artifact"]["work"]


def test_the_shared_title_and_year_come_from_jellyfin_like_find(
    sharing,
    monkeypatch,
    jellyfin_movie,
):
    _fake, _factory, service = sharing
    _catalog_metadata(monkeypatch, jellyfin_movie)
    work = prepare(service)["preview"]["artifact"]["work"]
    assert (work["title"], work["year"]) == ("Planes, Trains and Automobiles", 1987)


def test_automatic_movie_association_uses_both_ids_and_preserves_manual_override(
    sharing,
    monkeypatch,
    jellyfin_movie,
):
    _, factory, service = sharing
    requests = _catalog_metadata(monkeypatch, jellyfin_movie)
    context = service.source.describe(SourceRef("scan", "scan"))
    assert context["mediaIdentitySource"] == "jellyfin"
    assert [entry["value"] for entry in context["mediaIdentity"]["identifiers"]] == ["2609", "1771"]
    work = _default_preview(service)
    assert (work["tmdb"], work["tvdb"], work["kind"]) == ("2609", "1771", "movie")
    assert requests == ["j" * 32] * 2
    override = prepare(service)["preview"]["artifact"]["work"]
    assert (override["tmdb"], override["tvdb"]) == ("603", None)
    with factory() as db:
        assert db.get(MediaItemRow, "item").confirmed_identity_json is None
        assert db.query(CommunityOperationRow).count() == 0


def test_confirmed_source_association_takes_precedence(sharing, monkeypatch, jellyfin_movie):
    _, factory, service = sharing
    requests = _catalog_metadata(monkeypatch, jellyfin_movie)
    with factory() as db:
        db.get(MediaItemRow, "item").confirmed_identity_json = (
            TypeAdapter(MediaIdentity).dump_json(MOVIE).decode()
        )
        db.commit()
    context = service.source.describe(SourceRef("scan", "scan"))
    assert context["mediaIdentitySource"] == "confirmed"
    assert context["mediaIdentity"]["identifiers"][0]["value"] == "603"
    assert requests == []
    assert _default_preview(service)["tmdb"] == "603"


@pytest.mark.parametrize("failure", ["unavailable", "other_item", "other_type", "other_server"])
def test_optional_catalog_metadata_failure_preserves_manual_preview(
    sharing,
    monkeypatch,
    jellyfin_movie,
    failure,
):
    _, _factory, service = sharing
    server_id = "s" * 32
    if failure == "unavailable":
        item = JellyfinError("Unavailable")
    elif failure == "other_item":
        item = jellyfin_movie.model_copy(update={"id": "x" * 32})
    elif failure == "other_type":
        item = jellyfin_movie.model_copy(update={"item_type": "Episode"})
    else:
        item, server_id = jellyfin_movie, "https://other.example"
    requests = _catalog_metadata(monkeypatch, item, server_id=server_id)
    context = service.source.describe(SourceRef("scan", "scan"))
    assert context["mediaIdentitySource"] is None and context["mediaIdentity"] is None
    with pytest.raises(CommunityFailure, match="media_identity_required"):
        _default_preview(service)
    work = prepare(service)["preview"]["artifact"]["work"]
    assert (work["tmdb"], work["title"]) == ("603", "M")
    if failure == "other_server":
        assert requests == []


def test_automatic_episode_uses_series_ids_and_aired_numbering(sharing, monkeypatch):
    _, factory, service = sharing
    with factory() as db:
        db.get(MediaItemRow, "item").item_type = "Episode"
        db.commit()
    item = JellyfinMediaItem(
        id="j" * 32,
        item_type="Episode",
        name="Special",
        media_identity=normalize_jellyfin(
            {
                "Type": "Episode",
                "SeriesId": "series",
                "ProviderIds": {"Tvdb": "901"},
                "ParentIndexNumber": 0,
                "IndexNumber": 2,
            },
            series={"Type": "Series", "Id": "series", "ProviderIds": {"Tvdb": "800"}},
        ),
    )
    _catalog_metadata(monkeypatch, item)
    context = service.source.describe(SourceRef("scan", "scan"))
    assert context["mediaIdentitySource"] == "jellyfin"
    assert context["mediaIdentity"]["identifiers"] == []
    assert context["mediaIdentity"]["series_identifiers"][0]["value"] == "800"
    work = _default_preview(service)
    assert (work["kind"], work["tvdb"], work["season"], work["episode"]) == ("episode", "800", 0, 2)
