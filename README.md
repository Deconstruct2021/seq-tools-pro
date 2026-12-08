# seq-tools-pro

Command-line tools for image sequences: png, jpg, tif, exr, dpx and webp. It lists a sequence, checks it, renumbers it, fills gaps, builds a contact sheet, and prints an ffmpeg encode command.

It is aimed at everyday VFX, AI-video and editorial work. Python 3.10 or newer is required. The runtime dependencies are the standard library only.

It pairs with:

- https://github.com/Deconstruct2021/resolve-helpers
- https://github.com/Deconstruct2021/comfy-utility-nodes

## Install

```bash
python -m pip install -e .
```

`seq-tools-pro --help` lists the commands. Add `--json` before or after the command name for JSON on stdout.

ffmpeg is optional. `contact` and `encode --run` use an ffmpeg binary already on `PATH`, or the path you pass with `--ffmpeg`. This tool never downloads ffmpeg.

## Commands

### ls

Find every sequence in one folder. The frame number is the last run of digits before the extension. Padding is the width of that run. A folder can hold more than one sequence.

```text
shot.[1001-1240]#4.exr
  frames: 233
  gaps: 1100-1105, 1200
```

`shot.[1001-1240]#4.exr` means prefix `shot.`, frames 1001 through 1240, 4-digit padding, extension `.exr`. Gaps are the missing numbers inside that span. Search is not recursive. A single numbered file is a one-frame sequence, so a still named `plate2.png` is listed. Files with no frame number are ignored, and so are AppleDouble names that start with `._`.

`shot.0999.exr` and `shot.1001.exr` are one sequence (both 4 digits). `shot.999.exr` is a different sequence from `shot.1001.exr`, because the padding differs.

### check

Look for missing frames, zero-byte files, truncated files, mismatched width, height or bit depth, and consecutive frames with the same SHA-256. WebP and BigTIFF are marked unchecked: the file is hashed and sized, and the dimensions are not read.

```text
shot.[1001-1010]#4.png
  missing: 1005
  zero-byte: 1002
  truncated: 1003 (incomplete png)
  mismatch: frame 1007 is 8x8 16-bit; reference frame 1001 is 8x8 8-bit
  duplicate: frame 1009 matches frame 1008
```

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | No problems. Unchecked WebP or BigTIFF can still be exit 0. |
| 1 | A problem was found. |
| 64 | Usage error, such as a bad argument or a missing path. |

The other commands use 64 for usage errors and 1 when an operation fails. `encode --run` returns ffmpeg's exit code when ffmpeg actually starts.

### renumber

Change padding, add an offset, or renumber so the first frame becomes `--start`. Gaps stay gaps: frames 10, 11, 13 with `--start 100` become 100, 101, 103.

The default is a dry run. Nothing is renamed until you pass `--apply`. The rename is two-phase, so a frame can move onto a name that another frame in the set still occupies. If the destination exists and is not part of the rename, the command refuses and leaves the folder alone. An undo log is written next to the frames. Reverse it with `renumber --undo LOG`, which is also a dry run until `--apply`.

```bash
seq-tools-pro renumber shots/shot.1001.exr --start 1001 --pad 4
seq-tools-pro renumber shots/shot.1001.exr --start 1001 --pad 4 --apply
seq-tools-pro renumber --undo shots/seq-tools-pro-undo-20260101T000000Z-aaaaaaaa.json --apply
```

Frame numbers have to fit the padding and cannot become negative.

### fill

Copy the previous existing frame into each gap, or hard-link it with `--hardlink`. Dry run unless `--apply`. A hole is filled from the last real frame before it, not from the next frame. Hard links have to stay on the same filesystem. If a later copy or link fails, frames created by that run are removed.

```bash
seq-tools-pro fill shots/shot.1001.exr
seq-tools-pro fill shots/shot.1001.exr --hardlink --apply
```

Filled frames are byte-for-byte copies, so `check` will report them as duplicate consecutive frames. That is what a hold fill is.

### contact

Build a contact sheet of every Nth existing frame and burn in the frame number. The default is every frame, 4 columns, and a 320-pixel-wide 16:9 box. Thumbnails are letterboxed, not cropped. The output file is overwritten. At most 200 frames are accepted; raise `--every` for a long sequence.

```bash
seq-tools-pro contact shots/shot.1001.exr --every 10 --output sheet.png
```

This needs ffmpeg, and a font ffmpeg can draw. Drawing uses `drawtext` and `tile`.

### encode

Print an ffmpeg command. It is not executed unless you pass `--run`. The first line of text output is the command. The printed command is POSIX-quoted. `--run` executes the argument list directly and does not use a shell.

```bash
seq-tools-pro encode shots/shot.1001.exr --codec prores422 --fps 24 --output shot.mov
seq-tools-pro encode shots/shot.1001.exr --codec h264 --fps 24000/1001 --output shot.mp4 --run
```

| `--codec` | ffmpeg |
| --- | --- |
| `prores422` | `prores_ks` profile 2 (ProRes 422, not 422 HQ), `yuv422p10le` |
| `prores4444` | `prores_ks` profile 4, `yuva444p10le` |
| `h264` | `libx264`, `yuv420p`, CRF 18, preset medium, `+faststart` |
| `h265` | `libx265`, `yuv420p`, CRF 20, preset medium, `hvc1`, `+faststart` |

`prores_422`, `prores_4444`, `h.264`, `h.265` and `hevc` are accepted as names for the same four codecs.

Default colour metadata is bt.709, tv range. Override it with `--color-primaries`, `--color-transfer`, `--color-space` and `--color-range` (`tv` or `pc`). The British spellings `--colour-primaries` and so on work too. These are metadata flags. They do not convert linear EXR into display-referred video. This tool does not apply a display transform.

The input is an image2 pattern (`shot.%04d.exr`) plus `-start_number` and `-frames:v`. `%` in the prefix is escaped for ffmpeg. If the sequence has gaps, the command is still printed and `--run` is refused; fill the gaps first. The default is not to overwrite the output (`-n`). Pass `--overwrite` to replace it.

Your ffmpeg build has to be able to decode the frames. This tool does not ship codecs.

## What the header check does not do

`check` reads headers with the standard library. A file can pass and still look wrong.

- PNG chunk CRCs are checked, and the IDAT stream is inflated up to 512 MiB uncompressed. Interlaced PNG is inflated, but the reconstructed size is only compared for non-interlaced images.
- JPEG must contain a start-of-frame marker and an end-of-image marker. The scan is not decoded.
- Classic TIFF strip and tile byte ranges must sit inside the file. They are not decompressed. BigTIFF is unchecked.
- Single-part scanline EXR chunk ranges are checked, and so are one-level tiled EXR ranges. Multipart files are checked through their offset tables, not chunk bodies. Deep EXR payloads are not validated. An EXR header larger than 4 MiB is reported truncated.
- DPX uses the file size and image offset stored in the header. Uncompressed 8, 16 and 32-bit elements must be at least `width * height * components * bytes` long. 10-bit and 12-bit packing is not reconstructed.
- WebP dimensions and bit depth are unchecked.
- Duplicate detection hashes whole files. It compares frame N with frame N+1 when both exist. It does not compare pixels, so identical pictures with different metadata are not reported, and a hold-fill will be.

## JSON

`--json` prints one JSON object on stdout. Text mode stays the default. A `check` report looks like this:

```json
{
  "ok": false,
  "sequences": [
    {
      "pattern": "shot.[1-4]#1.png",
      "frame_count": 3,
      "missing_count": 1,
      "ok": false,
      "missing": [{"start": 3, "end": 3}],
      "zero_byte": [],
      "truncated": [],
      "mismatch": [],
      "duplicate": [],
      "unchecked": []
    }
  ]
}
```

`encode` JSON includes `argv`, `command`, `warnings`, `ffmpeg_found` and `ran`.

## Development

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

See `CONTRIBUTING.md`.

## Licence

MIT. Copyright (c) 2026 Deconstruct.
