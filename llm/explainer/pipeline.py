"""Multi-stage agentic explainer orchestrator:
1. Chunk Curator -> picks most important / visually explainable paper chunks
2. Storyboard Director -> turns curated chunks into a scene-by-scene narrative
3. Manim Code Architect -> writes runnable Manim CE Python script (LaTeX-free default)
4. AST Safety Reviewer -> deterministic import/call/syntax verification
"""

from __future__ import annotations

from typing import Any

from llm.explainer.codegen import generate_manim_code
from llm.explainer.curator import curate_explainer_chunks
from llm.explainer.storyboard import generate_storyboard


def run_explainer_pipeline(
    *,
    topic: str,
    papers: list[dict[str, Any]],
    rag_chunks: list[dict[str, Any]] | None = None,
    paper_id: str | None = None,
    expertise_level: str = "intermediate",
    use_latex: bool = False,
    max_chunks: int = 6,
    model: str | None = None,
) -> dict[str, Any]:
    """Run all 4 explainer agents sequentially and return storyboard, code, chunks & validation."""
    level = expertise_level if expertise_level in ("beginner", "intermediate", "advanced") else "intermediate"

    # Stage 1: Chunk Curator agent
    curation = curate_explainer_chunks(
        topic=topic,
        papers=papers,
        rag_chunks=rag_chunks,
        paper_id=paper_id,
        expertise_level=level,
        max_chunks=max_chunks,
        model=model,
    )
    selected_chunks = curation["selected_chunks"]

    # Stage 2: Storyboard Director agent (grounded in curated chunks)
    storyboard = generate_storyboard(
        topic=topic,
        selected_chunks=selected_chunks,
        expertise_level=level,
        model=model,
    )
    storyboard["curated_chunks"] = [
        {
            "chunk_id": c.get("chunk_id"),
            "paper_id": c.get("paper_id"),
            "title": c.get("title"),
            "section": c.get("section"),
            "excerpt": str(c.get("content") or "")[:240],
        }
        for c in selected_chunks
    ]
    storyboard["curation"] = {
        "total_candidates": curation["total_candidates"],
        "selection_method": curation["selection_method"],
        "rationale": curation["selection_rationale"],
    }

    # Stage 3 & 4: Manim Code Architect + deterministic AST Safety Reviewer
    codegen = generate_manim_code(
        storyboard=storyboard,
        use_latex=use_latex,
        model=model,
    )
    validation = codegen["validation"]
    scene_class = (validation.get("scene_classes") or ["PaperExplainer"])[0]

    return {
        "title": storyboard.get("title") or f"Explainer: {topic[:80]}",
        "expertise_level": level,
        "duration_seconds": int(storyboard.get("total_duration_seconds") or 0),
        "storyboard": storyboard,
        "manim_code": codegen["code"],
        "scene_class": scene_class,
        "validation_status": "valid" if validation.get("valid") else "invalid",
        "validation_errors": list(validation.get("errors") or []),
        "validation_warnings": list(validation.get("warnings") or []),
        "pipeline_methods": {
            "curator": curation["selection_method"],
            "storyboard": storyboard.get("method", "deterministic_fallback"),
            "codegen": codegen.get("method", "deterministic_template"),
        },
    }
