# Contributing

seq-tools-pro is a small community tool. Issues and pull requests are welcome.

## Setup

Python 3.10 or newer.

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

Runtime code stays on the standard library. pytest is a development dependency only. ffmpeg is optional and is never downloaded by this project; tests that need it skip themselves when it is not on `PATH`.

## Tests

Tests build tiny synthetic images in temporary directories. Do not add captured frames, downloaded pictures, or binary fixtures.

Command construction for `contact` and `encode` is tested without running ffmpeg. Keep it that way when you change the command line.

## Pull requests

- Cover command-line behaviour with tests.
- Update the README when a default or a limit changes.
- Do not add personal information, private paths, or internal names. The author name on the licence is Deconstruct.
- New image fixtures must be generated in the tests, not checked in.

## Licence

By contributing, you agree that your contribution is under the MIT licence in `LICENSE`.
