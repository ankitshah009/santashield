"""Stream progress while reviewing only the workshop's four synthetic requests."""

from collections.abc import Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .agent import Workshop
from .policy import CAP_CENTS
from .workshop import SHIPMENTS


def run_inbox(store: Workshop, session_id: str) -> Iterator[dict]:
    """Process independent cases concurrently, with at most one rescue per original."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = {
            pool.submit(store.review, session_id, case, item.incoming): (case, "review")
            for case, item in SHIPMENTS.items()
        }
        while pending:
            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                case, stage = pending.pop(future)
                manifest = SHIPMENTS[case].manifest
                # Normal provider failures are already recorded by Workshop. Keep even
                # unexpected worker failures private and continue the independent cases.
                if future.exception() is not None:
                    yield {
                        "case_id": case,
                        "stage": stage,
                        "outcome": "held",
                        "verdict": "hold",
                        "attempted": False,
                        "assessment_ok": False,
                        "quantity": 0,
                    }
                    continue

                result = future.result()
                assessed = result["assessment"] is not None
                if (
                    stage == "review"
                    and result["verdict"] == "block"
                    and result["can_rescue"]
                    and assessed
                    and manifest.amount_cents <= CAP_CENTS
                ):
                    rescue = pool.submit(store.rescue, session_id, result["id"])
                    pending[rescue] = (case, "rescue")

                # The full review contains message quotes, receipts and session history.
                # Only count a new release, never a previously signed duplicate.
                yield {
                    "case_id": case,
                    "stage": stage,
                    "outcome": result["outcome"],
                    "verdict": result["verdict"],
                    "attempted": result["attempted"],
                    "assessment_ok": assessed,
                    "quantity": manifest.quantity if result["outcome"] == "released" else 0,
                }
