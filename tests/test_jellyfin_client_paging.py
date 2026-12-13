"""The Jellyfin client reads every page of a listing."""

from __future__ import annotations

import httpx

from scanner.integrations.jellyfin import JellyfinClient


def _paged_folder(total: int, *, malformed: frozenset[int] = frozenset()):
    """Serve `/Items` pages from `total` children; indexes in `malformed` are not objects."""
    requests: list[dict[str, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        requests.append(params)
        start, limit = int(params["StartIndex"]), int(params["Limit"])
        records = [
            "malformed" if index in malformed else {
                "Id": f"{index:032x}", "Name": f"Film {index}", "Type": "Movie"
            }
            for index in range(start, min(total, start + limit))
        ]
        return httpx.Response(200, json={"Items": records, "TotalRecordCount": total})

    return answer, requests


def _client(answer) -> JellyfinClient:
    return JellyfinClient(
        "http://jellyfin.test", "synthetic", httpx.Client(transport=httpx.MockTransport(answer))
    )


def test_children_of_a_large_folder_are_not_truncated_at_one_page():
    answer, requests = _paged_folder(1_203)

    children = _client(answer).children("f" * 32)

    assert len({child.id for child in children}) == 1_203
    assert [request["StartIndex"] for request in requests] == ["0", "500", "1000"]
    assert {request["Recursive"] for request in requests} == {"false"}


def test_paging_advances_past_malformed_records_without_stopping_early():
    answer, requests = _paged_folder(700, malformed=frozenset({3, 650}))

    items = _client(answer).all_items("f" * 32)

    assert len({item.id for item in items}) == 698
    assert [request["StartIndex"] for request in requests] == ["0", "500"]


def test_series_context_lookups_are_batched_to_bound_the_request_line():
    series_ids = [f"{index:032x}" for index in range(1, 251)]
    lookups: list[list[str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if "Ids" in params:
            ids = params["Ids"].split(",")
            lookups.append(ids)
            return httpx.Response(
                200, json={"Items": [{"Id": i, "Type": "Series", "ProviderIds": {}} for i in ids]}
            )
        episodes = [
            {"Id": f"e{index:031x}", "Name": "Pilot", "Type": "Episode", "SeriesId": series}
            for index, series in enumerate(series_ids)
        ]
        return httpx.Response(200, json={"Items": episodes})

    _client(answer).items("f" * 32, limit=500)

    assert [len(batch) for batch in lookups] == [100, 100, 50]
    assert sorted(i for batch in lookups for i in batch) == series_ids
