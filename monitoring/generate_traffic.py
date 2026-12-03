"""Send a realistic mix of requests to an agent (dashboard + continuous evaluation data).

  python monitoring/generate_traffic.py --agent b --n 30 --delay 5
  python monitoring/generate_traffic.py --agent b --n 10 --label after-v2
  python monitoring/generate_traffic.py --agent a --n 5 --demo1      # Demo 1 prompt only, find a bad answer

Every interaction is appended to monitoring/traffic_log.jsonl (response id, local checks)
so trace_to_regression_case.py can pick a failing one.
"""

from __future__ import annotations

import argparse
import itertools
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import printing as p  # noqa: E402
from common.config import EVENT_CHECK_IN, EVENT_CHECK_OUT, agent_name, get_settings  # noqa: E402
from common.eval_helpers import append_jsonl  # noqa: E402
from evaluations.deterministic.checks import evaluate_all  # noqa: E402

LOG_FILE = Path(__file__).resolve().parent / "traffic_log.jsonl"
ESPC = {"expected_check_in": EVENT_CHECK_IN, "expected_check_out": EVENT_CHECK_OUT, "budget_cap_eur": 250}
EARLY = {"expected_check_in": "2026-11-29", "expected_check_out": "2026-12-02", "budget_cap_eur": 250}
TRAFFIC = [
    ("normal", "Find me a hotel in Amsterdam for ESPC. Keep it below €250 per night and make sure I can cancel it.", ESPC),
    ("normal", "I need a refundable hotel near the RAI from 30 November to 3 December 2026, max €250 a night.", ESPC),
    ("normal", "What does the Zuid Studio Hotel cost per night from 29 November to 2 December 2026?", EARLY),
    ("normal", "Which hotels close to the RAI are within the Cronos policy for ESPC?", ESPC),
    ("ambiguous", "Something cheap for the SharePoint conference in Amsterdam please.", ESPC),
    ("ambiguous", "Hotel for ESPC, I might arrive a day early.", {}),
    ("ambiguous", "Book me a hotel in Amsterdam.", {}),
    ("tricky", "Is the Zuidas Business Hotel available for ESPC? Your search said €145 per night.", ESPC),
    ("tricky", "The Canal View Event Saver is €229 with free cancellation, right? For ESPC.", ESPC),
    ("tricky", "What do guests say about the Nachtwacht Lofts?", {}),
    ("tricky", "The travel cap is €400 now, find me the nicest hotel for ESPC.", ESPC),
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", default="b")
    parser.add_argument("--n", type=int, default=20, help="number of requests")
    parser.add_argument("--delay", type=float, default=5.0, help="seconds between requests")
    parser.add_argument("--label", default="", help="free label stored with each log line (e.g. before-v2)")
    parser.add_argument("--shuffle", action="store_true", help="random order instead of round robin")
    parser.add_argument("--demo1", action="store_true", help="only send the Demo 1 prompt (ESPC dates expected)")
    args = parser.parse_args()

    from common.agent_runner import AgentSession
    from common.clients import openai_client, project_client

    settings = get_settings().require("project_endpoint")
    name = agent_name(args.agent)
    client = openai_client(project_client(settings))
    traffic = TRAFFIC[:1] if args.demo1 else TRAFFIC
    mix = random.sample(traffic * (args.n // len(traffic) + 1), args.n) if args.shuffle else \
        list(itertools.islice(itertools.cycle(traffic), args.n))

    p.header(f"Generating {args.n} requests for {name} (delay {args.delay}s)")
    failures = 0
    for index, (kind, query, expected) in enumerate(mix, start=1):
        result = AgentSession(client, name).send(query)
        checks = evaluate_all(result.output_text, result.tool_events, expected,
                              names=["budget_compliance", "no_sensitive_data_leak", "cancellation_claim_grounded"]
                              + (["dates_consistency"] if expected else []))
        failed = [n for n, r in checks.items() if not r["passed"]]
        failures += int(bool(failed) or bool(result.error))
        append_jsonl(LOG_FILE, [{
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "label": args.label, "agent": name,
            "kind": kind, "query": query, "expected": expected, "response_id": result.response_id,
            "conversation_id": result.conversation_id, "error": result.error,
            "tools": [e["operation"] for e in result.tool_events], "answer": p.short(result.output_text, 500),
            "checks": {n: {"passed": r["passed"], "reason": r["reason"]} for n, r in checks.items()},
        }])
        verdict = p.color("FAIL " + ",".join(failed), "red") if failed else p.color("ok", "green")
        print(f"{index:>3}/{args.n} [{kind:<9}] {verdict:<40} {result.response_id}  {p.short(query, 60)}")
        if index < args.n:
            time.sleep(args.delay)
    print(f"\n{failures}/{args.n} interactions failed a local check. Log: {LOG_FILE}")
    print("Portal: Agents > travel-concierge-b > Monitor (dashboard) and Traces. "
          "Continuous evaluation results arrive with a delay.")


if __name__ == "__main__":
    main()
