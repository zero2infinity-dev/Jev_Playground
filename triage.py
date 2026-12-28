"""Support-ticket triage with a System One model (Jev or Laya).

Asks three typed questions about each ticket (Choice, Score, Noul) in a
single call, then lets plain Python decide what to do with the answers.

    uv run triage.py            # Laya, runs locally (default)
    uv run triage.py --jev      # TypeSafe Jev, needs TYPESAFE_API_KEY
    uv run triage.py --kev      # Kev GGUF from LM Studio, served by ggmlc's laya binary
"""

import os
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault("USE_TF", "0")  # avoids a transformers/TensorFlow hang in laya.load()

from dotenv import load_dotenv

load_dotenv()  # picks up TYPESAFE_API_KEY from .env if present

TICKETS = [
    "Hi, I've been trying to connect my Stripe account for 3 days and the integration keeps failing. I'm losing sales. Please help ASAP.",
    "I was charged twice for my March invoice. Can someone refund the duplicate?",
    "What's the price difference between the Team and Enterprise plans?",
    "THIS IS THE THIRD TIME I'M WRITING. Your app deleted my data. Unacceptable.",
]

# Same wire format for Jev and Laya.
QUESTIONS = {
    "department": {
        "type": "choice",
        "instructions": "Which team should handle this",
        "criteria": {
            "billing": "Payment or subscription issues",
            "technical": "Bugs or integration problems",
            "sales": "Pricing or account questions",
        },
    },
    "frustration": {
        "type": "score",
        "instructions": "How frustrated the customer appears",
        "criteria": [
            "Calm, just stating facts",
            "Frustrated but civil",
            "Very angry, strong language",
            "Totally furious, threatening to leave or sue",
        ],
    },
    "is_urgent": {
        "type": "noul",
        "instructions": "The message conveys urgency or time-sensitivity",
    },
}

# Below this confidence we don't trust the routing and send it to a human.
MIN_CONFIDENCE = 0.6


def jev_backend():
    from typesafe_sdk import TypeSafeClient

    client = TypeSafeClient()  # reads TYPESAFE_API_KEY, defaults to jev-latest

    def ask(state):
        response = client.system_one(state=state, questions=QUESTIONS)
        answers = {k: a.model_dump() for k, a in response.answers.items()}
        return answers, response.model

    return ask


def laya_backend():
    import laya

    agent = laya.load("convaiinnovations/laya")  # English checkpoint, ~800 MB on first run

    def ask(state):
        return agent.predict(state, QUESTIONS)["answers"], "laya (local)"

    return ask


LMSTUDIO_MODELS = Path.home() / ".lmstudio" / "models"
KEV_PORT = 8765


def find_laya_server() -> str:
    """The ggmlc `laya` binary, which serves Kev GGUFs over /v1/systemone."""
    for candidate in (os.environ.get("LAYA_BIN"), Path(__file__).parent / "bin" / "laya"):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    if found := shutil.which("laya"):
        return found
    raise SystemExit(
        "Kev needs the ggmlc `laya` server binary. Download laya-macos-arm64-metal.tar.gz from\n"
        "https://github.com/monatis/ggmlc/releases/latest and extract it to ./bin/laya\n"
        "(or set LAYA_BIN to its path)."
    )


def choose_kev_model() -> Path:
    models = sorted(
        p for p in LMSTUDIO_MODELS.glob("*/kev-*/*.gguf") if not p.name.startswith("downloading_")
    )
    if not models:
        raise SystemExit(f"No kev-* GGUFs found under {LMSTUDIO_MODELS}")

    print("Local Kev models:")
    for i, path in enumerate(models, 1):
        print(f"  {i}) {path.parent.name}  ({path.stat().st_size / 1e6:.0f} MB, {path.name})")
    while True:
        pick = input(f"Choose a model [1-{len(models)}]: ").strip()
        if pick.isdigit() and 1 <= int(pick) <= len(models):
            return models[int(pick) - 1]
        print("  Invalid choice.")


def kev_backend():
    import atexit
    import subprocess
    import urllib.request

    from typesafe_sdk import TypeSafeClient

    laya_bin = find_laya_server()
    gguf = choose_kev_model()
    # The GGUF registers under its own family (e.g. "kev-0.8b"), not "english".
    family = gguf.parent.name.removesuffix("-GGUF")
    log = open(Path(__file__).parent / "laya-serve.log", "w")
    server = subprocess.Popen(
        [laya_bin, "serve", str(gguf), "--family", family,
         "--port", str(KEV_PORT), "--device", "auto"],
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    atexit.register(server.terminate)

    base_url = f"http://127.0.0.1:{KEV_PORT}"
    for _ in range(120):  # wait up to 60 s for the model to load
        if server.poll() is not None:
            raise SystemExit(f"laya server exited with code {server.returncode}")
        try:
            urllib.request.urlopen(f"{base_url}/health", timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    else:
        raise SystemExit("laya server did not become healthy within 60 s")

    # laya serve speaks the TypeSafe API, so the official SDK works unchanged. The model
    # must be set explicitly: the SDK default "jev-latest" is routed to the english family.
    client = TypeSafeClient(api_key="local", base_url=base_url, model=family, timeout=120)

    def ask(state):
        response = client.system_one(state=state, questions=QUESTIONS)
        answers = {k: a.model_dump() for k, a in response.answers.items()}
        return answers, f"{response.model} (local, {gguf.name})"

    return ask


def main() -> None:
    if "--jev" in sys.argv:
        name, backend = "Jev", jev_backend
    elif "--kev" in sys.argv:
        name, backend = "Kev", kev_backend
    else:
        name, backend = "Laya", laya_backend
    print(f"Loading {name}…")
    ask = backend()

    for i, ticket in enumerate(TICKETS, 1):
        start = time.perf_counter()
        answers, model = ask(ticket)
        ms = (time.perf_counter() - start) * 1000

        dept = answers["department"]
        frustration = answers["frustration"]
        urgent = answers["is_urgent"]

        queue = dept["choice"] if dept["confidence"] >= MIN_CONFIDENCE else "human-review"
        priority = "HIGH" if urgent["noul"] > 0.5 or frustration["score"] >= 0.75 * (len(QUESTIONS['frustration']['criteria'])-1) else "normal"

        print(f"\n#{i} {ticket[:100]}{'…' if len(ticket) > 100 else ''}")
        print(f"   department : {dept['choice']} (confidence {dept['confidence']:.2f})")
        print(f"   frustration: {frustration['score']:.2f} / {len(QUESTIONS['frustration']['criteria'])-1}")
        print(f"   urgent     : p={urgent['noul']:.4f}")
        print(f"   → route to {queue}, priority {priority}   [{ms:.0f} ms]")

    print(f"\nModel: {model}")


if __name__ == "__main__":
    main()
