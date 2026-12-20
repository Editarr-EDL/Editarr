"""Command-line entry point for the spoken sexual-content evaluation harness.

Run as `editarr-evaluate-audio` or `python -m scanner.evaluation.audio_eval`; see
docs/model-development.md for the data layout and every subcommand.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from scanner.evaluation.audio_eval.backends import NAMED_MODELS, BackendUnavailable
from scanner.evaluation.audio_eval.paths import AudioLayout, MissingInput
from scanner.evaluation.audio_eval.runner import run_all, run_model
from scanner.evaluation.audio_eval.scoring import DEFAULT_GRID_S, DEFAULT_TOLERANCE_S
from scanner.evaluation.audio_eval.sources import (
    DEFAULT_FILMS_PATH,
    FilmSourceError,
    build_films,
    resolve_sources,
)
from scanner.evaluation.audio_eval.summary import summarize
from scanner.evaluation.audio_eval.transcripts import DEFAULT_TRANSCRIBER, transcribe_film
from scanner.evaluation.audio_eval.viewer_install import install_viewer
from scanner.evaluation.folder_eval.paths import default_data_root
from scanner.evaluation.folder_eval.run_lock import ModelBusy
from scanner.pipeline.audio_units import MAX_WORDS

log = logging.getLogger("audio_eval")
# Qwen runs near real time (or slower), so it is scored separately with --max-minutes.
DEFAULT_MODELS = (
    "enguard-tiny-2m", "enguard-tiny-8m", "enguard-small-32m", "uget-sexual-content",
    "cbx-indic-17m", "cbx-indic-17m-sexprof",
    "better-profanity", "glin-profanity", "alt-profanity-check",
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="editarr-evaluate-audio",
        description="Evaluate transcript models against timed sexual-reference film tags.",
    )
    parser.add_argument("--data-root", type=Path, default=None,
                        help="Data root (default: $EDITARR_EVAL_DATA_ROOT or evaluation_data/)")
    parser.add_argument("-v", "--verbose", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)

    films = commands.add_parser("films", help="Resolve films and copy their tagged events")
    films.add_argument("--ground-truth-dir", type=Path)
    films.add_argument("--film", action="append", default=[], metavar="IMDB_ID=PATH")
    films.add_argument("--movies-dir", type=Path, help="Find listed films in this folder")
    films.add_argument("--local-config", type=Path)
    films.add_argument("--films-list", type=Path, default=DEFAULT_FILMS_PATH)
    films.add_argument("--tags", help="Comma-separated tag names (default: from the list)")
    films.add_argument("--only", action="append", default=[], metavar="IMDB_ID")

    transcribe = commands.add_parser("transcribe", help="Transcribe each film once")
    transcribe.add_argument("--transcriber", default=DEFAULT_TRANSCRIBER,
                            help="apple_speech, mlx_whisper, whisper, cohere_transcribe "
                                 "or cohere_transcribe_nano")
    transcribe.add_argument("--only", action="append", default=[], metavar="IMDB_ID")
    transcribe.add_argument("--force", action="store_true")
    transcribe.add_argument("--no-preview", action="store_true",
                            help="Skip the AAC preview the viewer plays")

    for name, help_text in (("run", "Score films with one model"),
                            ("run-all", "Score films with several models, one process each")):
        run = commands.add_parser(name, help=help_text)
        if name == "run":
            run.add_argument("--model", required=True,
                             help=f"{', '.join(NAMED_MODELS)}, hf:OWNER/REPO[@LABEL] "
                                  "or m2v:OWNER/REPO[@LABEL]")
            run.add_argument("--restart", action="store_true")
        else:
            run.add_argument("--models", default=",".join(DEFAULT_MODELS))
        run.add_argument("--allow-downloads", action="store_true")
        run.add_argument("--only", action="append", default=[], metavar="IMDB_ID")
        run.add_argument("--max-words", type=int, default=MAX_WORDS)
        run.add_argument("--merge-seconds", type=float, default=0.0)
        run.add_argument("--max-minutes", type=float, default=None,
                         help="Score only each film's opening minutes (for slow models)")

    summary = commands.add_parser("summarize", help="Write summary.json for the viewer")
    summary.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE_S)
    summary.add_argument("--grid", type=float, default=DEFAULT_GRID_S)
    align = commands.add_parser("align", help="Suggest per-film offsets from a model's flags")
    align.add_argument("--model", required=True, help="A model id with results")
    align.add_argument("--span", type=float, default=240.0, help="Search ± seconds")
    align.add_argument("--threshold", type=float, default=None)
    fast = ",".join(DEFAULT_MODELS)
    search = commands.add_parser("ensemble-search",
                                 help="Score every combination of sentence-level models")
    search.add_argument("--models", default=fast)
    search.add_argument("--top", type=int, default=15)
    ensemble = commands.add_parser("ensemble", help="Save a k-of-n ensemble as a model result")
    ensemble.add_argument("--models", required=True, help="ID[@THRESHOLD],... (default 0.5)")
    ensemble.add_argument("--min-votes", type=int, default=1)
    ensemble.add_argument("--id", default=None, help="Result id (default: derived)")
    commands.add_parser("viewer", help="Copy the viewer into _results/audio/")
    serve = commands.add_parser("serve", help="Serve the viewer and audio on 127.0.0.1")
    serve.add_argument("--port", type=int, default=8766)
    return parser


def _run_options(args: argparse.Namespace) -> list[str]:
    options = ["--max-words", str(args.max_words), "--merge-seconds", str(args.merge_seconds)]
    options += [f"--only={imdb_id}" for imdb_id in args.only]
    if args.max_minutes is not None:
        options += ["--max-minutes", str(args.max_minutes)]
    return options + (["--allow-downloads"] if args.allow_downloads else [])


def _print_rule(rule: dict) -> None:
    tags = " ".join(f"{tag} {value:.1%}" for tag, value in rule["recall_by_tag"].items()
                    if value is not None)
    print(f"  {rule['min_votes']} of [{', '.join(rule['members'])}]: recall {rule['recall']:.1%}"
          f" ({tags}), precision {rule['precision']:.1%}, F1 {rule['f1']:.3f}, "
          f"{rule['false_per_hour']} false/h ({rule['false_near_other_tag']} near other tags), "
          f"{rule['cost_s']} s")


def _ensemble_command(args: argparse.Namespace, layout: AudioLayout) -> None:
    from scanner.evaluation.audio_eval.ensemble import (
        UnitTable,
        pareto,
        parse_members,
        search,
        write_ensemble,
    )

    members = parse_members(args.models)
    table = UnitTable(layout, sorted({member.model_id for member in members}))
    if args.command == "ensemble":
        payload = write_ensemble(layout, table, members, args.min_votes, args.id)
        print(f"Saved {payload['model_id']}; run `summarize` to include it in the viewer")
        _print_rule({"members": payload["members"], "min_votes": args.min_votes,
                     "cost_s": table.cost_s(members),
                     **table.evaluate(table.fired(members, args.min_votes))})
        return
    rules = search(table, [member.model_id for member in members])
    print(f"{len(rules)} rules over {len(table.event_units)} tagged moments, "
          f"{table.hours:.1f} h. Best F1:")
    for rule in rules[: args.top]:
        _print_rule(rule)
    print("Recall vs false-flag frontier:")
    for rule in pareto(rules):
        _print_rule(rule)


def _dispatch(args: argparse.Namespace, layout: AudioLayout) -> int:
    only = set(args.only) if getattr(args, "only", None) else None
    if args.command == "films":
        sources = resolve_sources(layout, ground_truth_dir=args.ground_truth_dir,
                                  film_options=args.film, local_config=args.local_config,
                                  movies_dir=args.movies_dir)
        tags = [tag.strip() for tag in args.tags.split(",")] if args.tags else None
        payload = build_films(layout, sources, films_path=args.films_list, tags=tags, only=only)
        for film in payload["films"]:
            print(f"{film['title']} ({film['year']}): {len(film['events'])} events, "
                  f"{film['path']}")
    elif args.command == "transcribe":
        for film in layout.load_films()["films"]:
            if only and film["imdb_id"] not in only:
                continue
            result = transcribe_film(layout, film, model=args.transcriber, force=args.force,
                                     preview=not args.no_preview)
            print(f"{film['title']}: {len(result['segments'])} segments, "
                  f"{result['transcribe_s']}s ({result['transcriber_revision']})")
    elif args.command == "run":
        run_model(layout, args.model, allow_downloads=args.allow_downloads, only=only,
                  max_words=args.max_words, merge_s=args.merge_seconds, restart=args.restart,
                  max_minutes=args.max_minutes)
    elif args.command == "run-all":
        models = [model.strip() for model in args.models.split(",") if model.strip()]
        outcomes = run_all(layout, models, extra_args=_run_options(args))
        for model, code in outcomes.items():
            print(f"{model}: {'ok' if code == 0 else f'failed ({code})'}")
        if any(code != 0 for code in outcomes.values()):
            return 1
    elif args.command == "summarize":
        payload = summarize(layout, tolerance=args.tolerance, grid=args.grid)
        for model in payload["models"]:
            point = model["default"]
            print(f"{model['id']}: recall {point['recall']}, precision {point['precision']}, "
                  f"{model['speed']['x_realtime']}x realtime")
    elif args.command == "align":
        from scanner.evaluation.audio_eval.align import suggest_offsets

        for row in suggest_offsets(layout, args.model, span_s=args.span,
                                   threshold=args.threshold):
            print(f"{row['title']}: {row['caught_at_zero']}/{row['events']} at 0 s; best "
                  f"{row['caught_at_best']}/{row['events']} at {row['best_offset_s']:+g} s "
                  f"(current offset {row['current_offset_s']:+g} s)")
    elif args.command in {"ensemble-search", "ensemble"}:
        try:
            _ensemble_command(args, layout)
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    elif args.command == "viewer":
        install_viewer(layout)
        print(f"Viewer installed in {layout.results}")
    elif args.command == "serve":
        from scanner.evaluation.audio_eval.server import serve

        install_viewer(layout)
        serve(layout, args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    layout = AudioLayout((args.data_root or default_data_root()).expanduser())
    try:
        return _dispatch(args, layout)
    except (FilmSourceError, MissingInput, ModelBusy, BackendUnavailable) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
