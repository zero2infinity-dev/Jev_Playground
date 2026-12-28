# Jev Playground

A minimal demo of System One models: [Jev](https://docs.typesafe.ai/introduction) (TypeSafe, hosted API)
and [Laya](https://huggingface.co/convaiinnovations/laya) (Convai Innovations, open weights, runs locally).
`triage.py` sends support tickets with three typed questions (Choice, Score, Noul) and routes each
ticket in plain Python based on the answers and their confidence. Both models take the same question format.

## Run with Laya (local, no key needed)

    uv run triage.py

The first run downloads the ~800 MB English checkpoint to `~/.cache/huggingface`.

## Run with Jev

1. Create an API key at https://console.typesafe.ai/keys
2. `cp .env.example .env` and paste the key in
3. `uv run triage.py --jev`

## Run with Kev (local, via LM Studio downloads)

Kev GGUFs are compiled with [ggmlc](https://github.com/monatis/ggmlc) and can't run in LM Studio's
llama.cpp engine, but the files it downloaded (`~/.lmstudio/models/*/kev-*/`) are used directly.

1. Get the `laya` server binary from the [ggmlc releases](https://github.com/monatis/ggmlc/releases/latest)
   (`laya-macos-arm64-metal.tar.gz`) and extract it so the binary is at `./bin/laya`
   (or set `LAYA_BIN=/path/to/laya`).
2. `uv run triage.py --kev` and pick a model when prompted.

The script starts `laya serve` on port 8765, talks to it with the TypeSafe SDK, and stops it on exit.


