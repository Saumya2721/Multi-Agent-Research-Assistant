"""Agent 3 — Manim Code Architect: generates safe, runnable Manim CE Python scenes."""

from __future__ import annotations

import logging
import re
import textwrap
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from llm.core.config import settings
from llm.explainer.validator import validate_manim_code

logger = logging.getLogger(__name__)

_CODEGEN_PROMPT = """You are the Manim Code Architect agent.
Write a COMPLETE, RUNNABLE **Manim Community Edition (v0.18+)** Python script defining:
    class PaperExplainer(Scene):
        def construct(self):
            ...

Strict safety & compatibility rules:
1. Imports allowed ONLY: `from manim import *`, optional `import math`, `import numpy as np`.
2. NEVER import os, sys, subprocess, pathlib, socket, requests, urllib, json, or open files.
3. NEVER call eval, exec, compile, open, __import__, getattr, setattr.
4. {latex_rule}
5. Use modern Manim CE API (`Create`, NOT `ShowCreation`).
6. Aesthetic palette:
   - `self.camera.background_color = "#F6F2EA"`
   - Ink text: `"#1C1E1B"`, Muted text: `"#5C5B52"`
   - Deep forest teal accent: `"#1B564B"`, Warm amber highlight: `"#965A0B"`
7. Avoid overlapping text: use `VGroup(...).arrange(DOWN, buff=0.35)`, keep wrapped lines short (<= 55 chars), call `self.wait(1.5)` between steps, and `self.play(FadeOut(*self.mobjects))` between scenes.
8. Return ONLY raw Python code — no markdown explanation before or after."""


def _strip_code_fences(raw: str) -> str:
    text = (raw or "").strip()
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return text


def _wrap_py_str(text: str, width: int = 54, max_lines: int = 4) -> str:
    cleaned = " ".join(str(text or "").split())
    lines = textwrap.wrap(cleaned, width=width)[:max_lines]
    if not lines:
        return ""
    return "\n".join(lines)


def build_fallback_manim_code(storyboard: dict[str, Any]) -> str:
    """Guaranteed-valid, LaTeX-free Manim CE script generated deterministically from storyboard."""
    title = _wrap_py_str(storyboard.get("title") or "Research Explainer", width=42, max_lines=2)
    scenes = storyboard.get("scenes") or []

    lines: list[str] = [
        "from manim import *",
        "",
        "",
        "class PaperExplainer(Scene):",
        "    def construct(self):",
        '        self.camera.background_color = "#F6F2EA"',
        '        ink = "#1C1E1B"',
        '        muted = "#5C5B52"',
        '        teal = "#1B564B"',
        '        amber = "#965A0B"',
        '        card_bg = "#FFFDF8"',
        '        border = "#DAD2C3"',
        "",
        "        # Title Card",
        f"        heading = Text({title!r}, font_size=36, color=ink, weight=BOLD)",
        f'        sub = Text("Academic Research Explainer", font_size=20, color=teal)',
        "        rule = Line(LEFT * 3.5, RIGHT * 3.5, color=amber, stroke_width=2.5)",
        "        intro = VGroup(sub, heading, rule).arrange(DOWN, buff=0.35)",
        "        self.play(FadeIn(intro, shift=UP * 0.2), run_time=1.0)",
        "        self.wait(1.8)",
        "        self.play(FadeOut(intro), run_time=0.6)",
        "",
    ]

    for idx, sc in enumerate(scenes[:6], start=1):
        sc_title = _wrap_py_str(sc.get("title") or f"Scene {idx}", width=44, max_lines=2)
        sc_narr = _wrap_py_str(sc.get("narration") or "", width=54, max_lines=4)
        sc_vis = _wrap_py_str(sc.get("visual_plan") or "", width=56, max_lines=2)
        src_list = sc.get("source_refs") or []
        src_text = _wrap_py_str(f"Source: {src_list[0]}" if src_list else "", width=60, max_lines=1)
        wait_secs = max(1.5, min(4.0, float(sc.get("duration_seconds") or 10) / 4.0))

        lines.extend([
            f"        # Scene {idx}",
            f'        tag_{idx} = Text("SCENE {idx:02d}", font_size=16, color=teal)',
            f"        title_{idx} = Text({sc_title!r}, font_size=30, color=ink, weight=BOLD)",
            f"        body_{idx} = Text({sc_narr!r}, font_size=20, color=ink, line_spacing=1.25)",
            f"        card_{idx} = RoundedRectangle(width=10.5, height=3.1, corner_radius=0.18, fill_color=card_bg, fill_opacity=1, stroke_color=border, stroke_width=2)",
            f"        body_{idx}.move_to(card_{idx}.get_center())",
            f"        group_{idx} = VGroup(tag_{idx}, title_{idx}, VGroup(card_{idx}, body_{idx})).arrange(DOWN, buff=0.3)",
            f"        group_{idx}.move_to(ORIGIN + UP * 0.25)",
            f"        self.play(FadeIn(tag_{idx}), Write(title_{idx}), run_time=0.8)",
            f"        self.play(Create(card_{idx}), FadeIn(body_{idx}, shift=UP * 0.15), run_time=0.9)",
        ])
        if sc_vis:
            lines.extend([
                f"        vis_{idx} = Text({('Visual cue: ' + sc_vis)!r}, font_size=14, color=amber)",
                f"        vis_{idx}.next_to(group_{idx}, DOWN, buff=0.28)",
                f"        self.play(FadeIn(vis_{idx}), run_time=0.4)",
            ])
        if src_text:
            lines.extend([
                f"        src_{idx} = Text({src_text!r}, font_size=13, color=muted)",
                f"        src_{idx}.to_edge(DOWN, buff=0.35)",
                f"        self.play(FadeIn(src_{idx}), run_time=0.3)",
            ])
        lines.extend([
            f"        self.wait({wait_secs:.1f})",
            "        self.play(FadeOut(*self.mobjects), run_time=0.5)",
            "",
        ])

    return "\n".join(lines).rstrip() + "\n"


def generate_manim_code(
    *,
    storyboard: dict[str, Any],
    use_latex: bool = False,
    model: str | None = None,
) -> dict[str, Any]:
    """Generate and AST-validate a Manim CE script from a storyboard (1 repair retry + fallback)."""
    if not settings.groq_api_key:
        code = build_fallback_manim_code(storyboard)
        val = validate_manim_code(code, use_latex=use_latex)
        return {"code": code, "validation": val, "method": "deterministic_template"}

    latex_rule = (
        "You may use MathTex for simple formulas if helpful, otherwise Text."
        if use_latex
        else "Do NOT use Tex or MathTex (LaTeX may not be installed). Use Text() and geometric shapes only."
    )
    sys_msg = SystemMessage(content=_CODEGEN_PROMPT.format(latex_rule=latex_rule))
    sb_summary = json_dump_safe(storyboard)

    try:
        llm = ChatGroq(
            model=model or settings.model,
            api_key=settings.groq_api_key,
            temperature=0.15,
            max_tokens=2200,
        )
        raw = str(llm.invoke([sys_msg, HumanMessage(content=f"Storyboard JSON:\n{sb_summary}")]).content)
        code = _strip_code_fences(raw)
        val = validate_manim_code(code, use_latex=use_latex)
        if val["valid"]:
            return {"code": code, "validation": val, "method": "groq_codegen"}

        # Max 1 targeted repair retry passing exact AST validation errors
        repair_prompt = (
            f"The previous Manim script failed validation:\n- "
            + "\n- ".join(val["errors"])
            + f"\n\nFix ONLY these errors and return the complete runnable Python script:\n\n{code}"
        )
        repaired_raw = str(llm.invoke([sys_msg, HumanMessage(content=repair_prompt)]).content)
        repaired = _strip_code_fences(repaired_raw)
        val2 = validate_manim_code(repaired, use_latex=use_latex)
        if val2["valid"]:
            return {"code": repaired, "validation": val2, "method": "groq_codegen_repaired"}
        logger.warning("Manim codegen repair still invalid (%s); using deterministic template", val2["errors"])
    except Exception as exc:
        logger.warning("Manim Code Architect LLM failed; using deterministic template: %s", exc)

    fallback = build_fallback_manim_code(storyboard)
    return {
        "code": fallback,
        "validation": validate_manim_code(fallback, use_latex=use_latex),
        "method": "deterministic_template",
    }


def json_dump_safe(obj: dict[str, Any]) -> str:
    import json

    return json.dumps(obj, indent=2, ensure_ascii=False)[:6000]
