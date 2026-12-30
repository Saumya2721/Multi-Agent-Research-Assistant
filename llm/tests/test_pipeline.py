"""
End-to-end smoke test for the research pipeline.
Runs with a hardcoded topic to validate agent handoffs and output format.
"""

import logging
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def main():
    from backend.services.research import stream_research

    topic = "retrieval-augmented generation"
    print(f"\n{'='*70}")
    print(f"  SMOKE TEST: Multi-Agent Research Assistant")
    print(f"  Topic: {topic!r}")
    print(f"{'='*70}\n")

    start = time.time()

    # Run the full pipeline
    initial_state = {
        "topic": topic,
        "retry_count": 0,
        "errors": [],
    }

    print("Running pipeline...\n")

    # Stream through each node
    final_state = {}
    for step in stream_research(initial_state, stream_mode="updates"):
        for node_name, update in step.items():
            status = update.get("status", "")
            print(f"  [{node_name}] status={status}")

            # Merge updates into final state
            for k, v in update.items():
                if k == "errors" and k in final_state:
                    final_state[k] = final_state[k] + v
                else:
                    final_state[k] = v

    elapsed = time.time() - start

    print(f"\n{'='*70}")
    print(f"  Pipeline completed in {elapsed:.1f}s")
    print(f"{'='*70}\n")

    # ── Validate results ──────────────────────────────────────────────────

    papers = final_state.get("papers_completed", [])
    formatted = final_state.get("formatted_output", "")
    errors = final_state.get("errors", [])

    print(f"Papers found: {len(papers)}")
    print(f"Output length: {len(formatted)} chars")
    print(f"Errors logged: {len(errors)}")

    # Validation checks
    checks_passed = 0
    checks_total = 0

    def check(name: str, condition: bool):
        nonlocal checks_passed, checks_total
        checks_total += 1
        status = "✅ PASS" if condition else "❌ FAIL"
        print(f"  {status}: {name}")
        if condition:
            checks_passed += 1

    print(f"\n--- Validation ---")
    check("At least 1 paper returned", len(papers) >= 1)
    check("Formatted output is non-empty", len(formatted) > 100)
    check("Output contains topic", topic.lower() in formatted.lower())
    check("Output contains 'Synthesis'", "Synthesis" in formatted)
    check("Output contains 'References'", "References" in formatted)

    for i, paper in enumerate(papers[:3]):  # check first 3
        title = paper.get("title", "")
        summary = paper.get("summary", {})
        quotes = paper.get("quotes", [])
        citation = paper.get("citation_string", "")

        check(f"Paper {i+1} has title", bool(title))
        check(f"Paper {i+1} has summary.tldr", bool(summary.get("tldr")))
        check(f"Paper {i+1} has quotes list", isinstance(quotes, list) and len(quotes) > 0)
        check(f"Paper {i+1} has citation string", bool(citation))

    print(f"\n--- Results: {checks_passed}/{checks_total} checks passed ---")

    # Print the formatted output
    print(f"\n{'='*70}")
    print("  FORMATTED OUTPUT")
    print(f"{'='*70}\n")
    print(formatted)

    if errors:
        print(f"\n--- Logged Errors/Warnings ---")
        for e in errors:
            print(f"  ⚠️  {e}")

    return checks_passed == checks_total


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
