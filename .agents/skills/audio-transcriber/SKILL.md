---
name: audio-transcriber
description: Transcribe speech to timestamped text with local Whisper (openai/whisper-large-v3-turbo, int8) from a local audio/video file or the address of an audio file, such as a podcast enclosure. Use when a platform has no captions, for podcasts and livestreams, or when the user asks to "transcribe" a recording.
license: MIT
compatibility: fsh with the extra `audio` (faster-whisper); GPU optional (WHISPER_DEVICE=auto).
metadata:
  author: finsocnet
  version: "2.0.0"
  priority: "P1"
  status: ready
  phase: "4"
  spec: specs/05-platform-skills.md
---

# Audio Transcriber

The only model fsh scripts run (ADR-002 exception: speech-to-text, not reasoning). Other skills call it and build their own ContentRecord from its segments.

## When to use

- A platform skill reports no captions/transcript.
- "Transcribe this audio/video/podcast/livestream".

## Before you start

- Speech to text is an extra. Without it `transcribe` answers `UNSUPPORTED` with the command that installs it, before it loads anything: in a checkout `uv sync --extra audio`; for the command alone `uv tool install --reinstall-package fsh "fsh[audio] @ git+https://github.com/kimnt93/fsh"`. Installing is the user's choice: show the command. What it brings: `docs/getting-started.md`.
- The Whisper model downloads on first use (~1.6 GB).

## Commands

```bash
S=.agents/skills/audio-transcriber/scripts/transcribe.py
uv run $S transcribe <path-or-audio-url> [--language auto|en|vi|…] [--content-id ID]
```

| Command | Returns |
|---|---|
| `transcribe <path-or-audio-url>` | `{segments:[{start_sec,end_sec,text}], language, model, duration_sec, cache_path}` |

Not a platform adapter: it returns segments and does not write to the database itself. Output is the JSON envelope `{ok, command, data, warnings, meta}`.

An address must lead to an audio file; at most 500 MB are loaded. A web page, also one with a video on it, is refused (`UNSUPPORTED`): leave it and tell the user. The request goes through the client of fsh with its limits (`docs/exploring.md`), so it can wait for its turn, and sites with a warning are refused (`URL_REFUSED`).

## Procedure

1. Called by another skill: run `transcribe`; the caller merges segments into ≤ 45 s windows and stores its own ContentRecord.
2. User asks to transcribe a URL: run the matching platform skill's `fetch --ingest` instead (it calls this skill and stores the result). A local recording: `document-reader fetch <path> --ingest --run R` (it calls this skill). The cache means the audio is transcribed only once.

## Stored as

| Field | Value |
|---|---|
| cache | `data/transcripts/<sha256(audio)[:16]>.json` — same audio is never transcribed twice |
| output | segments with `start_sec`, `end_sec`, `text`; language detected |

## Errors

| Exit · code | Do |
|---|---|
| 2 `USAGE` / `RUN_REQUIRED` | fix the call; writes need `--run R` |
| 2 `UNSUPPORTED` / `URL_REFUSED` | the extra `audio` is missing (the hint has the command), the address is no audio file, or fsh does not read it: leave it, and tell the user |
| 4 `RATE_LIMITED` / `BUDGET_EXHAUSTED` | stop this platform; queue item → `deferred` with `retry_after_sec` |
| 5 `NOT_FOUND` / `GONE` | queue item → `failed`; already stored content stays (status `gone`) |
| 1 `INTERNAL` | `kb lesson add --skill audio-transcriber --kind script_bug …` with the error, then report |

## Notes

- VAD filter on, `word_timestamps=False`.
- `--diarize` (speaker labels via whisperX/pyannote) is a later option, not part of v2.


## References

- `references/platform_notes.md` — endpoints, selectors and open items to verify; record platform changes here.
- `references/model_guide.md` — Whisper model, device and compute type
