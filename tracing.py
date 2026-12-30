"""A flight recorder: saves every step of a run, so we can see later what happened.

See the last run:   .venv/bin/python tracing.py
See another run:    .venv/bin/python tracing.py traces/<file>
"""

import json
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

FOLDER = Path("traces")


class Trace:
    """Records one run. Each line is saved at once, so a crash or a hang loses nothing."""

    def __init__(self, **details):
        FOLDER.mkdir(exist_ok=True)
        name = f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{uuid.uuid4().hex[:4]}.jsonl"
        self.file = FOLDER / name
        self.started = time.monotonic()
        self.count = 0
        self.write(event="run started", **details)

    def write(self, **line):
        line = {"at": round(time.monotonic() - self.started, 2), **line}
        with self.file.open("a") as file:
            file.write(json.dumps(line, default=str) + "\n")

    @contextmanager
    def step(self, kind, name, **details):
        """Record when a step starts and ends. Put results in the dictionary it gives you."""
        self.count += 1
        number = self.count
        self.write(event="step started", step=number, kind=kind, name=name, **details)
        start = time.monotonic()
        result = {}
        try:
            yield result
        except BaseException as error:
            result["error"] = f"{type(error).__name__}: {error}"[:300]
            raise
        finally:
            seconds = round(time.monotonic() - start, 2)
            self.write(event="step ended", step=number, seconds=seconds, **result)


def short(value, length=110):
    text = value if isinstance(value, str) else json.dumps(value)
    text = " ".join(text.split())
    return text if len(text) <= length else text[:length] + "..."


def show(file):
    """Print one run as a timeline."""
    lines = [json.loads(line) for line in Path(file).read_text().splitlines()]
    ends = {line["step"]: line for line in lines if line["event"] == "step ended"}
    spent = {}
    print(file)
    for line in lines:
        if line["event"] == "run started":
            print(f"Alert: {short(line['alert'])}\nModel: {line['model']}\n")
            print(f"{'at':>7} {'took':>7}  step")
        elif line["event"] == "step started":
            end = ends.get(line["step"])
            took = f"{end['seconds']:.1f}s" if end else "?"
            print(f"{line['at']:>6.1f}s {took:>7}  {line['kind']}: {line['name']} "
                  f"{short(line.get('args', ''))}")
            if not end:
                print(f"{'':>17}  NEVER FINISHED: the run stopped or hung here")
                continue
            spent[line["kind"]] = spent.get(line["kind"], 0) + end["seconds"]
            if line["kind"] == "human":  # approval happens inside a tool step, so count it once
                spent["tool"] = spent.get("tool", 0) - end["seconds"]
            for key in ("tokens", "waited", "asked_for", "result", "approved", "error"):
                if end.get(key) not in (None, 0, [], ""):
                    print(f"{'':>17}  {key}: {short(end[key])}")
        elif line["event"] == "run ended":
            print(f"\nEnded after {line['at']:.1f}s: {line['outcome']}")
            print(f"Tokens: {line['tokens']}")
    if lines[-1]["event"] != "run ended":
        print("\nThis run never ended properly.")
    print("Time spent:", ", ".join(f"{kind} {seconds:.1f}s" for kind, seconds in spent.items()))


if __name__ == "__main__":
    files = sys.argv[1:] or [str(file) for file in sorted(FOLDER.glob("*.jsonl"))[-1:]]
    if not files:
        sys.exit("No runs recorded yet.")
    show(files[0])
