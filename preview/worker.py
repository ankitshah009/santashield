"""One isolated task for the local spending demonstration. All inputs are internal."""

import json
import os
import sys
import time
from pathlib import Path

from .exchange import Exchange
from .ledger import Ledger

LOST_ACK = 75


def main() -> None:
    task = json.load(sys.stdin)
    path = Path(task["path"])
    if task["op"] == "bid":
        ledger = Ledger(path)
        # Don't let the fastest interpreter finish before the others have even started.
        gate = Path(task["gate"])
        (gate / str(os.getpid())).touch(exist_ok=False)
        until = time.monotonic() + 10
        while len(list(gate.iterdir())) < task["count"]:
            if time.monotonic() > until:
                raise TimeoutError("Not all bidders reached the barrier.")
            time.sleep(0.002)
        ledger.reserve(task["pool"], task["id"], task["agent"], task["cents"])
        print(json.dumps(os.getpid()))
    elif task["op"] == "deliver":
        receipt = Exchange(path).send(task["ticket"])
        if task["lose_ack"]:
            # The exchange has committed. Terminate without flushing a reply.
            os._exit(LOST_ACK)
        print(json.dumps(receipt))
    else:
        raise ValueError("Unrecognized worker operation.")


if __name__ == "__main__":
    main()
