import csv
import json
from pathlib import Path

import pytest

from scanner.evaluation.audio_eval import runner
from scanner.evaluation.audio_eval.backends.base import AudioBackend, unit_flags
from scanner.evaluation.audio_eval.paths import AudioLayout, write_json
from scanner.evaluation.audio_eval.scoring import score_film
from scanner.evaluation.audio_eval.sources import (
    build_films,
    find_in_movies_dir,
    resolve_sources,
)
from scanner.evaluation.audio_eval.summary import summarize
from scanner.pipeline.audio_classifiers import positive_index
from scanner.pipeline.audio_units import transcript_units


def _film(events, context=()):
    return {"imdb_id": "tt1", "events": list(events), "context_events": list(context)}


def _event(event_id, start, end, tag="sexual_reference"):
    return {"id": event_id, "tag": tag, "start": start, "end": end}


def _flag(start, end, score, sexual=True, label=None):
    return {"start": start, "end": end, "score": score, "text": f"at {start}",
            "sexual": sexual, "label": label}


def test_events_match_flags_within_the_grid_window_and_threshold():
    film = _film(
        [_event("a", 150, 150), _event("b", 600, 606), _event("c", 900, 900)],
        context=[_event("p", 1200, 1200, tag="profanity")],
    )
    flags = [
        _flag(158.0, 159.0, 0.9),   # inside 150 + 6 s grid + 3 s tolerance
        _flag(601.0, 602.0, 0.3),   # below threshold: best score is still reported
        _flag(903.0, 904.0, 1.0, sexual=False, label="vulgarity: balls"),
        _flag(1201.0, 1202.0, 0.8),  # unmatched, but beside a profanity tag
        _flag(3000.0, 3001.0, 0.7),  # unmatched
    ]

    scored = score_film(film, flags, threshold=0.5, tolerance=3, grid=6)

    by_id = {event["id"]: event for event in scored["events"]}
    assert by_id["a"]["caught"] and by_id["a"]["evidence"]["start"] == 158.0
    assert not by_id["b"]["caught"] and by_id["b"]["score"] == 0.3
    assert not by_id["c"]["caught"] and by_id["c"]["other"] == "vulgarity: balls"
    assert (scored["flags"], scored["matched"]) == (3, 1)
    assert [flag["near_other_tag"] for flag in scored["unmatched"]] == [True, False]


def test_flags_just_outside_the_window_are_missed():
    film = _film([_event("a", 150, 150)])
    scored = score_film(film, [_flag(159.5, 160.0, 1.0), _flag(140.0, 146.5, 1.0)],
                        threshold=0.5, tolerance=3, grid=6)
    assert not scored["events"][0]["caught"]


def test_long_segments_split_at_sentence_ends_and_units_can_merge():
    words = [{"word": f"w{index}{'.' if index in (4, 9) else ''}", "start_seconds": index,
              "end_seconds": index + 0.5} for index in range(12)]
    segments = [
        {"text": "Short one.", "start_seconds": 0.0, "end_seconds": 1.0, "words": []},
        {"text": " ".join(word["word"] for word in words), "start_seconds": 20.0,
         "end_seconds": 32.0, "words": [{**w, "start_seconds": w["start_seconds"] + 20,
                                         "end_seconds": w["end_seconds"] + 20} for w in words]},
    ]

    units = transcript_units(segments, max_words=8)
    assert [unit["text"] for unit in units] == [
        "Short one.", "w0 w1 w2 w3 w4.", "w5 w6 w7 w8 w9.", "w10 w11"]
    assert units[2]["start"] == 25.0 and units[2]["end"] == 29.5

    merged = transcript_units(segments, max_words=8, merge_s=6)
    assert [unit["text"] for unit in merged] == [
        "Short one.", "w0 w1 w2 w3 w4. w5 w6 w7 w8 w9.", "w10 w11"]


@pytest.mark.parametrize(
    ("labels", "explicit", "expected"),
    [
        (["FAIL", "PASS"], None, 0),
        (["LABEL_0", "LABEL_1"], None, 1),
        (["safe", "unsafe"], None, 1),
        (["non_sexual", "sexual"], None, 1),
        (["a", "b", "c"], "c", 2),
    ],
)
def test_positive_label_selection(labels, explicit, expected):
    assert positive_index(labels, explicit) == expected


def test_ambiguous_multiclass_labels_need_an_explicit_choice():
    with pytest.raises(ValueError):
        positive_index(["a", "b", "c"], None)


def test_movies_dir_lookup_prefers_title_and_year(tmp_path):
    for relative in ("This.is.40.2012/This.is.40.2012.mkv", "Suspiria.1977/Suspiria.mkv",
                     "Suspiria/Suspiria.mkv", "RRR/RRR.mkv", "RRR/.hidden/RRR.mkv"):
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_bytes(b"")

    assert find_in_movies_dir(tmp_path, "This Is 40", 2012).name == "This.is.40.2012.mkv"
    assert find_in_movies_dir(tmp_path, "Suspiria", 2018) == tmp_path / "Suspiria/Suspiria.mkv"
    assert find_in_movies_dir(tmp_path, "RRR", 2022) == tmp_path / "RRR/RRR.mkv"
    assert find_in_movies_dir(tmp_path, "Air", 2023) is None


def _ground_truth(directory):
    directory.mkdir()
    with (directory / "movies.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["imdb_id", "name", "title_main", "year", "duration_sec"])
        writer.writerow(["tt1", "Film One", "Film One", "2020", "600"])
    with (directory / "tag_timestamps.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["", "imdb_id", "category", "tag_name", "start_approx", "end_approx"])
        writer.writerow(["7", "tt1", "language", "sexual_reference", "60", "66"])
        writer.writerow(["8", "tt1", "sexual", "sexually_suggestive", "120", "120"])
        writer.writerow(["9", "tt1", "language", "profanity", "300", "300"])
        writer.writerow(["10", "tt2", "language", "sexual_reference", "10", "10"])


class _StubBackend(AudioBackend):
    model_id = "stub"
    display_name = "Stub"
    family = "test"

    def load(self):
        pass

    def classify(self, film, units, segments):
        return unit_flags(units, [0.9 if "sex" in unit["text"] else 0.1 for unit in units])


def test_films_run_and_summary_report_each_tagged_moment(tmp_path, monkeypatch):
    _ground_truth(tmp_path / "gt")
    video = tmp_path / "film.mkv"
    video.write_bytes(b"")
    films_list = tmp_path / "films.json"
    films_list.write_text(json.dumps({
        "tags": ["sexual_reference", "sexually_suggestive"],
        "films": [{"title": "Film One", "year": 2020, "imdb_id": "tt1"}],
    }))
    monkeypatch.setattr("scanner.evaluation.audio_eval.sources.probe_duration", lambda path: 600.0)
    layout = AudioLayout(tmp_path / "data")
    sources = resolve_sources(layout, ground_truth_dir=tmp_path / "gt",
                              film_options=[f"tt1={video}"])

    payload = build_films(layout, sources, films_path=films_list)
    assert [event["id"] for event in payload["films"][0]["events"]] == ["tt1:7", "tt1:8"]
    assert [event["tag"] for event in payload["films"][0]["context_events"]] == ["profanity"]

    write_json(layout.transcript("tt1"), {"transcriber_revision": "test", "segments": [
        {"text": "We had sex.", "start_seconds": 62.0, "end_seconds": 63.0, "words": []},
        {"text": "Pass the salt.", "start_seconds": 121.0, "end_seconds": 122.0, "words": []},
        {"text": "More sex talk.", "start_seconds": 400.0, "end_seconds": 401.0, "words": []},
    ]})
    monkeypatch.setattr(runner, "create_backend", lambda model, **_: _StubBackend())
    monkeypatch.setattr(runner, "configure_model_downloads", lambda allowed: None)

    result = runner.run_model(layout, "stub")
    assert result["films"]["tt1"]["units"] == 3
    assert result["run"]["load_s"] is not None

    summary = summarize(layout)
    model = summary["models"][0]
    assert model["default"]["recall_by_tag"]["sexual_reference"]["caught"] == 1
    assert model["default"]["recall_by_tag"]["sexually_suggestive"]["caught"] == 0
    assert (model["default"]["flags"], model["default"]["matched_flags"]) == (2, 1)
    assert [flag["text"] for flag in model["unmatched"]] == ["More sex talk."]
    rows = summary["films"][0]["events"]
    assert rows[0]["models"]["stub"]["caught"] is True
    assert rows[1]["models"]["stub"]["score"] == 0.1
    assert rows[0]["transcript"][0]["text"] == "We had sex."


def test_partial_runs_score_only_tags_inside_the_scored_minutes(tmp_path, monkeypatch):
    test_films_run_and_summary_report_each_tagged_moment(tmp_path, monkeypatch)
    layout = AudioLayout(tmp_path / "data")

    runner.run_model(layout, "stub", max_minutes=1.5)
    summary = summarize(layout)

    point = summary["models"][0]["default"]
    assert point["recall_by_tag"]["sexual_reference"] == {"caught": 1, "events": 1, "recall": 1.0}
    assert point["recall_by_tag"]["sexually_suggestive"]["events"] == 0
    assert (point["flags"], point["matched_flags"]) == (1, 1)
    assert summary["common_until_s"] == {"tt1": 90.0}
    assert summary["films"][0]["events"][1]["models"]["stub"] is None


def test_align_finds_the_offset_of_a_different_cut(tmp_path):
    from scanner.evaluation.audio_eval.align import suggest_offsets

    layout = AudioLayout(tmp_path)
    events = [_event(f"e{index}", 100.0 * index, 100.0 * index) for index in range(1, 6)]
    write_json(layout.films, {"tags": ["sexual_reference"], "films": [
        {"imdb_id": "tt1", "title": "Film", "events": events, "context_events": []}]})
    flags = [_flag(event["start"] - 20, event["start"] - 19, 1.0) for event in events]
    write_json(layout.model_result("m"), {"threshold": 0.5, "films": {"tt1": {"flags": flags}}})

    [row] = suggest_offsets(layout, "m", span_s=40, step_s=1)

    assert row["caught_at_zero"] == 0
    assert row["caught_at_best"] == 5 and -26 <= row["best_offset_s"] <= -14


def test_language_targets_count_every_flag_but_sexual_targets_do_not():
    from scanner.evaluation.audio_eval.scoring import on_target_flags

    flags = [_flag(1, 2, 1.0, sexual=False, label="swearing: shit")]
    assert on_target_flags(flags, ["sexual_reference"]) == flags
    assert on_target_flags(flags, ["sexual_reference", "profanity"])[0]["sexual"] is True


def test_blasphemy_targets_count_only_blasphemy_flags():
    from scanner.evaluation.audio_eval.scoring import on_target_flags

    qwen = _flag(1, 2, 1.0, sexual=False, label="blasphemy: Oh my God")
    rules = {**_flag(3, 4, 1.0, sexual=False, label="blasphemy: Jesus"), "tag": "blasphemy"}
    swearing = _flag(5, 6, 1.0, sexual=False, label="swearing: shit")
    classifier = _flag(7, 8, 0.9)
    scored = on_target_flags([qwen, rules, swearing, classifier], ["blasphemy"])
    assert [(flag["start"], flag["sexual"]) for flag in scored] == [(1, True), (3, True),
                                                                    (5, False)]
    assert not on_target_flags([rules], ["sexual_reference"])[0]["sexual"]


class _WordBackend(_StubBackend):
    model_id = "words"

    def classify(self, film, units, segments):
        return unit_flags(units, [0.8 if "talk" in unit["text"] or "had" in unit["text"]
                                  else 0.0 for unit in units])


def test_ensembles_vote_over_shared_sentence_units(tmp_path, monkeypatch):
    from scanner.evaluation.audio_eval.ensemble import (
        SCORE_THRESHOLDS,
        UnitTable,
        parse_members,
        search,
        write_ensemble,
    )

    test_films_run_and_summary_report_each_tagged_moment(tmp_path, monkeypatch)
    layout = AudioLayout(tmp_path / "data")
    monkeypatch.setattr(runner, "create_backend", lambda model, **_: _WordBackend())
    runner.run_model(layout, "words")

    members = parse_members("stub,words@0.5")
    table = UnitTable(layout, ["stub", "words"])
    both = table.evaluate(table.fired(members, 2))
    either = table.evaluate(table.fired(members, 1))
    assert (both["recall"], both["flags"], both["false_flags"]) == (0.5, 2, 1)
    assert either["flags"] == 2 and either["recall"] == 0.5
    options = len(SCORE_THRESHOLDS)
    assert len(search(table, ["stub", "words"])) == options * 2 + options**2 * 2

    write_ensemble(layout, table, members, 2, "ens-test")
    summary = summarize(layout)
    ensemble = next(model for model in summary["models"] if model["id"] == "ens-test")
    assert ensemble["default"]["matched_flags"] == 1
    assert ensemble["speed"]["units"] == 3 and ensemble["kind"] == "flags"


def test_preview_refuses_a_linked_audio_folder_and_replaces_planted_links(tmp_path, monkeypatch):
    from scanner.evaluation.audio_eval import transcripts

    def fake_ffmpeg(command, check):
        Path(command[-1]).write_bytes(b"mp3")

    monkeypatch.setattr(transcripts.subprocess, "run", fake_ffmpeg)
    monkeypatch.setattr(transcripts, "resolve_ffmpeg", lambda: "ffmpeg")
    layout = AudioLayout(tmp_path / "data")
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.mp3"
    victim.write_bytes(b"keep")
    layout.audio.mkdir(parents=True)
    destination = layout.preview_audio("tt1")
    (layout.audio / ".tt1.partial.mp3").symlink_to(victim)
    destination.symlink_to(victim)

    transcripts._encode_preview(tmp_path / "film.wav", destination)

    assert victim.read_bytes() == b"keep"
    assert not destination.is_symlink() and destination.read_bytes() == b"mp3"
    assert sorted(path.name for path in layout.audio.iterdir()) == [".tt1.partial.mp3",
                                                                     "tt1.mp3"]

    layout.audio.rename(tmp_path / "real-audio")
    layout.audio.symlink_to(outside)
    with pytest.raises(PermissionError):
        transcripts._encode_preview(tmp_path / "film.wav", layout.preview_audio("tt2"))
    assert sorted(path.name for path in outside.iterdir()) == ["victim.mp3"]


def test_run_all_fails_when_any_model_fails(tmp_path, monkeypatch, capsys):
    from scanner.commands import audio_eval_cli

    monkeypatch.setattr(audio_eval_cli, "run_all",
                        lambda layout, models, extra_args: {"a": 0, "b": 3})
    code = audio_eval_cli.main(["--data-root", str(tmp_path), "run-all", "--models", "a,b"])
    assert code == 1
    assert capsys.readouterr().out.splitlines() == ["a: ok", "b: failed (3)"]


def test_ensembles_refuse_members_with_different_unit_settings(tmp_path, monkeypatch, capsys):
    from scanner.commands import audio_eval_cli
    from scanner.evaluation.audio_eval.ensemble import UnitTable

    test_films_run_and_summary_report_each_tagged_moment(tmp_path, monkeypatch)
    layout = AudioLayout(tmp_path / "data")
    monkeypatch.setattr(runner, "create_backend", lambda model, **_: _WordBackend())
    runner.run_model(layout, "words", merge_s=6)

    with pytest.raises(ValueError, match="unit settings"):
        UnitTable(layout, ["stub", "words"])
    code = audio_eval_cli.main(["--data-root", str(layout.data_root), "ensemble",
                                "--models", "stub,words"])
    assert code == 2 and "unit settings" in capsys.readouterr().err


def test_rerun_rescores_a_film_whose_transcript_changed(tmp_path, monkeypatch):
    test_films_run_and_summary_report_each_tagged_moment(tmp_path, monkeypatch)
    layout = AudioLayout(tmp_path / "data")
    transcript = json.loads(layout.transcript("tt1").read_text())
    transcript["segments"].append(
        {"text": "Sex again.", "start_seconds": 500.0, "end_seconds": 501.0, "words": []})
    write_json(layout.transcript("tt1"), transcript)

    result = runner.run_model(layout, "stub")

    assert result["films"]["tt1"]["units"] == 4


def test_flags_starting_exactly_at_the_window_end_all_count():
    film = _film([_event("a", 150, 150)])
    flags = [_flag(159.0, 160.0, 0.3), _flag(159.0, 159.5, 0.9)]
    scored = score_film(film, flags, threshold=0.5, tolerance=3, grid=6)
    assert scored["events"][0]["caught"] and scored["events"][0]["score"] == 0.9


def test_specific_tag_events_match_only_flags_claiming_that_tag():
    from scanner.evaluation.audio_eval.scoring import on_target_flags

    film = _film([_event("s", 100, 100), _event("b", 500, 500, tag="blasphemy")])
    blasphemy = {**_flag(101, 102, 1.0, sexual=False), "tag": "blasphemy"}
    sexual = _flag(501, 502, 1.0)
    flags = on_target_flags([blasphemy, sexual], ["sexual_reference", "blasphemy"])

    scored = score_film(film, flags, threshold=0.5, tolerance=3, grid=6)

    assert [event["caught"] for event in scored["events"]] == [False, False]
    assert (scored["flags"], scored["matched"]) == (2, 0)

    matching = on_target_flags([{**blasphemy, "start": 501, "end": 502},
                                {**sexual, "start": 101, "end": 102}],
                               ["sexual_reference", "blasphemy"])
    scored = score_film(film, matching, threshold=0.5, tolerance=3, grid=6)
    assert [event["caught"] for event in scored["events"]] == [True, True]
    assert scored["matched"] == 2


def test_audio_viewer_rules_with_node():
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is required for the viewer tests")
    tests = sorted(str(path) for path in (Path(__file__).parent / "audio_eval_viewer").glob(
        "*.test.mjs"))
    result = subprocess.run([node, "--test", *tests], capture_output=True, text=True,
                            timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr


def test_ensembles_refuse_members_scored_on_an_older_transcript(tmp_path, monkeypatch, capsys):
    from scanner.commands import audio_eval_cli
    from scanner.evaluation.audio_eval.ensemble import UnitTable

    test_films_run_and_summary_report_each_tagged_moment(tmp_path, monkeypatch)
    layout = AudioLayout(tmp_path / "data")
    monkeypatch.setattr(runner, "create_backend", lambda model, **_: _WordBackend())
    runner.run_model(layout, "words")
    transcript = json.loads(layout.transcript("tt1").read_text())
    transcript["segments"][0]["text"] = "We had tea."
    write_json(layout.transcript("tt1"), transcript)
    runner.run_model(layout, "words")

    with pytest.raises(ValueError, match="stub scored an older transcript of tt1"):
        UnitTable(layout, ["stub", "words"])
    code = audio_eval_cli.main(["--data-root", str(layout.data_root), "ensemble",
                                "--models", "stub,words"])
    assert code == 2 and "older transcript" in capsys.readouterr().err


def test_ensembles_refuse_members_without_unit_flags(tmp_path, monkeypatch):
    from scanner.evaluation.audio_eval.ensemble import UnitTable

    test_films_run_and_summary_report_each_tagged_moment(tmp_path, monkeypatch)
    layout = AudioLayout(tmp_path / "data")
    result = json.loads(layout.model_result("stub").read_text())
    for flag in result["films"]["tt1"]["flags"]:
        del flag["unit"]
    write_json(layout.model_result("qwen"), result)

    with pytest.raises(ValueError, match="qwen flags spans, not transcript units"):
        UnitTable(layout, ["qwen", "stub"])


def test_ensembles_keep_each_flags_tag_eligibility(tmp_path, monkeypatch):
    from scanner.evaluation.audio_eval.ensemble import UnitTable, parse_members, write_ensemble

    layout = AudioLayout(tmp_path / "data")
    write_json(layout.films, {"tags": ["blasphemy", "sexual_reference"], "films": [{
        "imdb_id": "tt1", "title": "Film", "duration_s": 600, "context_events": [],
        "events": [_event("b", 60, 60, tag="blasphemy"), _event("s", 120, 120)]}]})
    write_json(layout.transcript("tt1"), {"transcriber_revision": "test", "segments": [
        {"text": "Oh God.", "start_seconds": 62.0, "end_seconds": 63.0, "words": []},
        {"text": "We had sex.", "start_seconds": 121.0, "end_seconds": 122.0, "words": []},
    ]})

    class _Blasphemy(_StubBackend):
        model_id = "rules"

        def classify(self, film, units, segments):
            return [{**flag, "tag": "blasphemy", "sexual": False}
                    for flag in unit_flags(units[:1], [1.0])]

    class _Sexual(_StubBackend):
        model_id = "enguard"

        def classify(self, film, units, segments):
            return unit_flags(units, [0.9] * len(units))

    monkeypatch.setattr(runner, "configure_model_downloads", lambda allowed: None)
    for backend in (_Blasphemy, _Sexual):
        monkeypatch.setattr(runner, "create_backend", lambda model, b=backend, **_: b())
        runner.run_model(layout, backend.model_id)

    table = UnitTable(layout, ["enguard", "rules"])
    sexual = table.evaluate(table.fired(parse_members("enguard"), 1))
    assert sexual["recall_by_tag"] == {"blasphemy": 0.0, "sexual_reference": 1.0}
    assert (sexual["flags"], sexual["false_flags"]) == (2, 1)
    both = table.evaluate(table.fired(parse_members("enguard,rules"), 1))
    assert both["recall_by_tag"] == {"blasphemy": 1.0, "sexual_reference": 1.0}
    assert (both["flags"], both["false_flags"]) == (3, 1)

    write_ensemble(layout, table, parse_members("enguard,rules"), 1, "ens-test")
    summary = {model["id"]: model["default"] for model in summarize(layout)["models"]}
    assert summary["ens-test"]["caught"] == 2
    assert (summary["ens-test"]["flags"], summary["ens-test"]["matched_flags"]) == (3, 2)
    assert summary["enguard"]["recall_by_tag"]["blasphemy"]["caught"] == 0


def test_summary_publishes_the_preview_clock_offset(tmp_path, monkeypatch):
    test_films_run_and_summary_report_each_tagged_moment(tmp_path, monkeypatch)
    layout = AudioLayout(tmp_path / "data")
    transcript = json.loads(layout.transcript("tt1").read_text())
    write_json(layout.transcript("tt1"), {**transcript, "playback_offset_s": 2.5,
                                          "preview": "audio/tt1.mp3"})

    film = summarize(layout)["films"][0]

    assert (film["preview"], film["preview_offset_s"]) == ("audio/tt1.mp3", 2.5)
