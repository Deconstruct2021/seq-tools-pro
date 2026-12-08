"""Command-line interface for seq-tools-pro."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from seq_tools_pro import __version__
from seq_tools_pro.check import check_path, format_check
from seq_tools_pro.contact import format_contact, run_contact
from seq_tools_pro.encode import canonical_codec, encode_payload, execute_encode, format_encode
from seq_tools_pro.errors import ToolError, UsageError
from seq_tools_pro.ffmpeg_util import resolve_ffmpeg
from seq_tools_pro.fill import apply_fill, fill_payload, format_fill, plan_fill
from seq_tools_pro.renumber import (
    apply_renames,
    format_renames,
    load_undo,
    plan_renumber,
    rename_payload,
    write_undo_log,
)
from seq_tools_pro.sequences import format_ls, load_one_sequence, ls_payload


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        sys.stderr.write(f"error: {message}\n")
        raise SystemExit(64)


def _padding(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("padding must be an integer") from exc
    if number < 1 or number > 12:
        raise argparse.ArgumentTypeError("padding must be from 1 to 12")
    return number


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected an integer") from exc
    if number < 1:
        raise argparse.ArgumentTypeError("expected a value >= 1")
    return number


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected an integer") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("expected a value >= 0")
    return number


def _at_least_two(value: str) -> int:
    number = _positive_int(value)
    if number < 2:
        raise argparse.ArgumentTypeError("expected a value >= 2")
    return number


def _fps(value: str) -> str:
    if re.fullmatch(r"\d+(\.\d+)?", value):
        if float(value) <= 0:
            raise argparse.ArgumentTypeError("fps must be > 0")
        return value
    if re.fullmatch(r"\d+/\d+", value):
        numerator, denominator = value.split("/")
        if int(numerator) <= 0 or int(denominator) <= 0:
            raise argparse.ArgumentTypeError("fps must be > 0")
        return value
    raise argparse.ArgumentTypeError("fps must be a number or a fraction like 24000/1001")


def _colour_token(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9.+_-]+", value):
        raise argparse.ArgumentTypeError("invalid colour value")
    return value


def _emit(payload: dict, as_json: bool, text: str) -> None:
    if as_json:
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    else:
        sys.stdout.write(text)


def _fail(as_json: bool, message: str) -> None:
    if as_json:
        sys.stdout.write(json.dumps({"ok": False, "error": message}, indent=2) + "\n")
    else:
        sys.stderr.write(f"error: {message}\n")


def _cmd_ls(args: argparse.Namespace) -> int:
    payload = ls_payload(Path(args.path))
    _emit(payload, args.json, format_ls(payload))
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    payload = check_path(Path(args.path))
    _emit(payload, args.json, format_check(payload))
    return 0 if payload["ok"] else 1


def _cmd_renumber(args: argparse.Namespace) -> int:
    if args.undo and args.path:
        raise UsageError("pass either a sequence path or --undo, not both")
    if args.undo:
        if args.pad is not None or args.offset is not None or args.start is not None:
            raise UsageError("--undo cannot be combined with --pad, --offset or --start")
        _directory, renames = load_undo(Path(args.undo))
        applied_moves = apply_renames(renames) if args.apply else []
        payload = rename_payload(
            renames,
            applied=bool(args.apply),
            undo_log=None,
            pattern="",
            directory=_directory,
        )
        if args.apply:
            payload["renames"] = [{"from": src, "to": dst} for src, dst in applied_moves]
        _emit(payload, args.json, format_renames(payload, undo=True))
        return 0
    if not args.path:
        raise UsageError("pass a sequence directory or one frame file")
    if args.pad is None and args.offset is None and args.start is None:
        raise UsageError("pass --pad, --offset, --start, or --undo")
    sequence = load_one_sequence(Path(args.path))
    renames = plan_renumber(sequence, pad=args.pad, offset=args.offset, start=args.start)
    if args.apply and args.undo_log:
        log_path = Path(args.undo_log)
        if log_path.exists():
            raise UsageError(f"undo log already exists: {log_path}")
        parent = log_path.parent
        if str(parent) not in ("", ".") and not parent.exists():
            raise UsageError(f"undo log directory not found: {parent}")
    undo_log = None
    if args.apply:
        moves = apply_renames(renames)
        if moves:
            log_path = write_undo_log(
                sequence.directory,
                moves,
                Path(args.undo_log) if args.undo_log else None,
            )
            undo_log = log_path.name if log_path.parent.resolve() == sequence.directory.resolve() else str(log_path)
    payload = rename_payload(
        renames,
        applied=bool(args.apply),
        undo_log=undo_log,
        pattern=sequence.pattern(),
        directory=sequence.directory,
    )
    _emit(payload, args.json, format_renames(payload, undo=False))
    return 0


def _cmd_fill(args: argparse.Namespace) -> int:
    sequence = load_one_sequence(Path(args.path))
    operations = plan_fill(sequence)
    if args.apply and operations:
        apply_fill(operations, hardlink=args.hardlink)
    payload = fill_payload(
        sequence,
        operations,
        applied=bool(args.apply and operations),
        hardlink=args.hardlink,
    )
    _emit(payload, args.json, format_fill(payload))
    return 0


def _cmd_contact(args: argparse.Namespace) -> int:
    sequence = load_one_sequence(Path(args.path))
    ffmpeg, found = resolve_ffmpeg(args.ffmpeg)
    if args.ffmpeg and not found:
        raise UsageError(f"ffmpeg not found: {args.ffmpeg}")
    payload = run_contact(
        sequence,
        ffmpeg=ffmpeg,
        ffmpeg_found=found,
        every=args.every,
        columns=args.cols,
        width=args.width,
        height=args.height,
        output=Path(args.output),
    )
    _emit(payload, args.json, format_contact(payload))
    return 0


def _cmd_encode(args: argparse.Namespace) -> int:
    # Validate the codec before touching the filesystem so a typo is a usage error.
    canonical_codec(args.codec)
    sequence = load_one_sequence(Path(args.path))
    output = Path(args.output)
    parent = output.parent
    if str(parent) not in ("", ".") and not parent.exists():
        raise UsageError(f"output directory not found: {parent}")
    ffmpeg, found = resolve_ffmpeg(args.ffmpeg)
    if args.run and args.ffmpeg and not found:
        raise UsageError(f"ffmpeg not found: {args.ffmpeg}")
    payload = encode_payload(
        sequence,
        ffmpeg=ffmpeg,
        ffmpeg_found=found,
        codec=args.codec,
        fps=args.fps,
        output=output,
        primaries=args.color_primaries,
        transfer=args.color_transfer,
        colorspace=args.color_space,
        color_range=args.color_range,
        overwrite=args.overwrite,
        ran=False,
    )
    code = 0
    if args.run:
        code = execute_encode(payload)
    _emit(payload, args.json, format_encode(payload))
    return code


def build_parser() -> Parser:
    parser = Parser(
        prog="seq-tools-pro",
        description=(
            "Community CLI for image sequences "
            "(png, jpg, tif, exr, dpx, webp). "
            "Pass --json before or after the command for JSON output."
        ),
    )
    parser.add_argument("--version", action="version", version=f"seq-tools-pro {__version__}")
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--json",
        action="store_true",
        help="print JSON on stdout instead of text",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print JSON on stdout instead of text",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ls_parser = sub.add_parser("ls", parents=[shared], help="list sequences in a folder")
    ls_parser.add_argument("path", help="directory, or one frame file")
    ls_parser.set_defaults(func=_cmd_ls)

    check_parser = sub.add_parser("check", parents=[shared], help="find gaps and bad frames")
    check_parser.add_argument("path", help="directory, or one frame file")
    check_parser.set_defaults(func=_cmd_check)

    renumber_parser = sub.add_parser(
        "renumber",
        parents=[shared],
        help="re-pad, offset or renumber (dry run unless --apply)",
    )
    renumber_parser.add_argument("path", nargs="?", help="directory with one sequence, or one frame file")
    renumber_parser.add_argument("--pad", type=_padding, help="zero-pad width, from 1 to 12")
    shift = renumber_parser.add_mutually_exclusive_group()
    shift.add_argument("--offset", type=int, help="add this to every frame number")
    shift.add_argument("--start", type=_non_negative_int, help="renumber so the first frame becomes this")
    renumber_parser.add_argument("--apply", action="store_true", help="perform the rename")
    renumber_parser.add_argument("--undo-log", help="write the undo log at this path")
    renumber_parser.add_argument("--undo", help="reverse an undo log (dry run unless --apply)")
    renumber_parser.set_defaults(func=_cmd_renumber)

    fill_parser = sub.add_parser(
        "fill",
        parents=[shared],
        help="fill gaps from the previous frame (dry run unless --apply)",
    )
    fill_parser.add_argument("path", help="directory with one sequence, or one frame file")
    fill_parser.add_argument(
        "--hardlink",
        action="store_true",
        help="hard-link the previous frame instead of copying it",
    )
    fill_parser.add_argument("--apply", action="store_true", help="write the missing frames")
    fill_parser.set_defaults(func=_cmd_fill)

    contact_parser = sub.add_parser(
        "contact",
        parents=[shared],
        help="make a contact sheet with ffmpeg",
    )
    contact_parser.add_argument("path", help="directory with one sequence, or one frame file")
    contact_parser.add_argument("--every", type=_positive_int, default=1, help="keep every Nth frame (default 1)")
    contact_parser.add_argument("--cols", type=_positive_int, default=4, help="sheet columns (default 4)")
    contact_parser.add_argument("--width", type=_at_least_two, default=320, help="thumbnail box width (default 320)")
    contact_parser.add_argument("--height", type=_at_least_two, help="thumbnail box height (default 16:9)")
    contact_parser.add_argument("--output", default="contact.png", help="output image (default contact.png)")
    contact_parser.add_argument("--ffmpeg", help="ffmpeg binary to use instead of PATH")
    contact_parser.set_defaults(func=_cmd_contact)

    encode_parser = sub.add_parser(
        "encode",
        parents=[shared],
        help="print an ffmpeg encode command; run it only with --run",
    )
    encode_parser.add_argument("path", help="directory with one sequence, or one frame file")
    encode_parser.add_argument(
        "--codec",
        required=True,
        help="prores422, prores4444, h264, or h265",
    )
    encode_parser.add_argument("--fps", type=_fps, required=True, help="frames per second, or a fraction")
    encode_parser.add_argument("--output", required=True, help="output movie path")
    encode_parser.add_argument(
        "--color-primaries",
        "--colour-primaries",
        type=_colour_token,
        default="bt709",
        help="output colour primaries (default bt709)",
    )
    encode_parser.add_argument(
        "--color-transfer",
        "--colour-transfer",
        type=_colour_token,
        default="bt709",
        help="output transfer characteristic (default bt709)",
    )
    encode_parser.add_argument(
        "--color-space",
        "--colour-space",
        type=_colour_token,
        default="bt709",
        help="output matrix (default bt709)",
    )
    encode_parser.add_argument(
        "--color-range",
        "--colour-range",
        choices=("tv", "pc"),
        default="tv",
        help="tv (limited) or pc (full); default tv",
    )
    encode_parser.add_argument("--overwrite", action="store_true", help="replace an existing output file")
    encode_parser.add_argument("--run", action="store_true", help="execute the command")
    encode_parser.add_argument("--ffmpeg", help="ffmpeg binary to use instead of PATH")
    encode_parser.set_defaults(func=_cmd_encode)
    return parser


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    as_json = False
    cleaned: list[str] = []
    for arg in argv:
        if arg == "--json":
            as_json = True
        else:
            cleaned.append(arg)
    parser = build_parser()
    try:
        args = parser.parse_args(cleaned)
    except SystemExit as exc:
        code = exc.code
        if code in (None, 0):
            return 0
        return int(code)
    args.json = as_json or bool(getattr(args, "json", False))
    if not getattr(args, "func", None):
        parser.print_help(sys.stderr)
        return 64
    try:
        return int(args.func(args))
    except UsageError as exc:
        _fail(bool(args.json), str(exc))
        return 64
    except ToolError as exc:
        _fail(bool(args.json), str(exc))
        return 1
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
