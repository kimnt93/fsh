# Speech to text

The one model that a script of fsh runs. It works on this computer; no recording goes anywhere.

| Command | Gives |
|---|---|
| `fsh read document fetch <recording> --ingest --run R` | the recording as a stored text |
| `fsh read podcast transcribe <file or address> [--language en]` | makes the transcript and keeps it, so that the same recording is never heard twice |

- It is an extra. Without it the answer is `UNSUPPORTED` with the command that installs it. That is the user's choice: show the command.
- The first use loads about 1.6 GB. Ten minutes of speech take about two to four minutes on a processor, less on a graphics card.
- An address has to lead to an audio file of at most 500 MB. A web page with a player on it is refused: leave it and tell the user.
- Look for a transcript first, on the site of the show or of the speaker. It is better than what a model hears.
- `WHISPER_MODEL`, `WHISPER_DEVICE` and `WHISPER_COMPUTE_TYPE` in `.env` choose the model and where it runs.
