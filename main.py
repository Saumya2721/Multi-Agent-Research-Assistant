"""
Main entry point for Multi-Agent Research Assistant.
Can run research directly from the command line or launch the Streamlit frontend.

Usage:
  python main.py
  python main.py --topic "Retrieval Augmented Generation"
  python main.py --ui
"""

import argparse
import sys
import subprocess
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Ensure project root is in sys.path
ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def run_cli(topic: str):
    from backend.services.research import run_research

    print(f"\n🔬 Starting Multi-Agent Research on: '{topic}'\n" + "=" * 60)
    initial_state = {
        "topic": topic,
        "search_queries": [],
        "retrieved_papers": [],
        "papers_with_text": [],
        "paper_summaries": [],
        "synthesized_summary": "",
        "verified_quotes": [],
        "final_output": "",
        "rag_indexed": False,
        "rag_chunk_count": 0,
        "retry_count": 0,
        "errors": [],
        "status": "starting",
    }

    result = run_research(initial_state)
    print("\n" + "=" * 60)
    print(result.get("final_output", "No output generated."))
    print("=" * 60)
    print(f"Status: {result.get('status')}")
    print(f"RAG Indexed: {result.get('rag_indexed')} ({result.get('rag_chunk_count', 0)} chunks)")


def launch_ui():
    frontend_dir = ROOT_DIR / "frontend"
    print(f"Starting React frontend from {frontend_dir} (or run `npm run dev` in frontend/)...")
    subprocess.run(["npm", "run", "dev"], cwd=str(frontend_dir), shell=True)


def main():
    parser = argparse.ArgumentParser(description="Multi-Agent Research Assistant")
    parser.add_argument("--topic", type=str, help="Research topic to investigate")
    parser.add_argument("--ui", action="store_true", help="Launch the Streamlit web UI")

    args = parser.parse_args()

    if args.ui:
        launch_ui()
    elif args.topic:
        run_cli(args.topic)
    else:
        print("No --topic specified. Launching Streamlit web interface...\n")
        launch_ui()


if __name__ == "__main__":
    main()
