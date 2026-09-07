"""
Streamlit frontend for the Multi-Agent Research Assistant.
Single input box for topic, progress indicator, and results view.
"""

import logging
import sys
import time
from pathlib import Path

# Ensure project root is in sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# ── Page Config ───────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Research Assistant",
    page_icon="🔬",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ────────────────────────────────────────────────────────────────

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

    * { font-family: 'Inter', sans-serif; }

    .main-header {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        font-size: 2.5rem;
        font-weight: 700;
        text-align: center;
        margin-bottom: 0.2rem;
    }

    .sub-header {
        text-align: center;
        color: #888;
        font-size: 1.1rem;
        margin-bottom: 2rem;
    }

    .paper-card {
        background: linear-gradient(135deg, rgba(102, 126, 234, 0.05), rgba(118, 75, 162, 0.05));
        border: 1px solid rgba(102, 126, 234, 0.2);
        border-radius: 12px;
        padding: 1.5rem;
        margin-bottom: 1rem;
        transition: transform 0.2s ease, box-shadow 0.2s ease;
    }

    .paper-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 8px 25px rgba(102, 126, 234, 0.15);
    }

    .synthesis-box {
        background: linear-gradient(135deg, rgba(102, 126, 234, 0.08), rgba(118, 75, 162, 0.08));
        border-left: 4px solid #667eea;
        border-radius: 0 12px 12px 0;
        padding: 1.5rem;
        margin: 1rem 0 2rem 0;
        font-size: 1.05rem;
        line-height: 1.7;
    }

    .quote-block {
        border-left: 3px solid #764ba2;
        padding-left: 1rem;
        margin: 0.5rem 0;
        color: #555;
        font-style: italic;
    }

    .badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 20px;
        font-size: 0.75rem;
        font-weight: 600;
        margin-right: 6px;
    }

    .badge-arxiv { background: #b31b1b20; color: #b31b1b; }
    .badge-s2 { background: #1857b620; color: #1857b6; }
    .badge-crossref { background: #f5842720; color: #f58427; }
    .badge-abstract { background: #ff990020; color: #cc7a00; }

    .stTextInput > div > div > input {
        border-radius: 12px;
        border: 2px solid rgba(102, 126, 234, 0.3);
        padding: 0.75rem 1rem;
        font-size: 1.1rem;
    }

    .stTextInput > div > div > input:focus {
        border-color: #667eea;
        box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.15);
    }

    div[data-testid="stButton"] > button {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
        border: none;
        border-radius: 12px;
        padding: 0.6rem 2rem;
        font-size: 1rem;
        font-weight: 600;
        width: 100%;
        transition: opacity 0.2s;
    }

    div[data-testid="stButton"] > button:hover {
        opacity: 0.9;
    }
</style>
""", unsafe_allow_html=True)

# ── Sidebar ───────────────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown("### ⚙️ Settings")

    from backend.config import settings, MODEL

    max_papers = st.slider(
        "Max papers to fetch",
        min_value=3, max_value=15, value=settings.max_papers,
        help="Number of papers to retrieve and analyze"
    )
    settings.max_papers = max_papers

    model_input = st.text_input(
        "Groq Model",
        value=settings.model,
        help="Change the Groq model used for summarization and quote extraction"
    )
    settings.model = model_input

    citation_style = st.selectbox(
        "Citation Style",
        options=["APA"],
        index=0,
    )
    settings.citation_style = citation_style.lower()

    st.markdown("---")
    st.markdown("### 📊 About")
    st.markdown(
        "Multi-agent research assistant powered by "
        "**LangGraph** + **Groq**. Searches arXiv, "
        "Semantic Scholar, and CrossRef."
    )

# ── Header ────────────────────────────────────────────────────────────────────

st.markdown('<p class="main-header">🔬 Research Assistant</p>', unsafe_allow_html=True)
st.markdown(
    '<p class="sub-header">Enter a research topic to find, summarize, and cite relevant academic papers</p>',
    unsafe_allow_html=True,
)

# ── Input ─────────────────────────────────────────────────────────────────────

col1, col2 = st.columns([5, 1])
with col1:
    topic = st.text_input(
        "Research Topic",
        placeholder="e.g., retrieval-augmented generation, graph neural networks, RLHF...",
        label_visibility="collapsed",
    )
with col2:
    search_clicked = st.button("🔍 Research", use_container_width=True)


# ── Helper: render results ────────────────────────────────────────────────────


def _source_badge(source: str) -> str:
    cls = {"arxiv": "badge-arxiv", "semantic_scholar": "badge-s2", "crossref": "badge-crossref"}.get(source, "")
    label = {"arxiv": "arXiv", "semantic_scholar": "Semantic Scholar", "crossref": "CrossRef"}.get(source, source)
    return f'<span class="badge {cls}">{label}</span>'


def render_results(result: dict):
    """Render the pipeline output in Streamlit."""
    papers = result.get("papers_completed", [])
    synthesis = result.get("synthesis", "")
    errors = result.get("errors", [])

    # Synthesis
    if synthesis:
        st.markdown("### 🧬 Synthesis")
        st.markdown(f'<div class="synthesis-box">{synthesis}</div>', unsafe_allow_html=True)

    # Papers
    st.markdown(f"### 📄 Papers ({len(papers)} found)")

    for i, paper in enumerate(papers, 1):
        title = paper.get("title", "Untitled")
        authors = ", ".join(paper.get("authors", [])[:3])
        if len(paper.get("authors", [])) > 3:
            authors += " et al."
        year = paper.get("year", "n.d.")
        url = paper.get("url", "#")
        source = paper.get("source", "")
        abstract_only = paper.get("abstract_only", True)
        summary = paper.get("summary", {})
        quotes = paper.get("quotes", [])
        citation = paper.get("citation_string", "")

        with st.expander(f"**{i}. {title}** ({year})", expanded=(i <= 3)):
            # Badges
            badges = _source_badge(source)
            if abstract_only:
                badges += '<span class="badge badge-abstract">Abstract Only</span>'
            st.markdown(f'{badges} — [{authors}]({url})', unsafe_allow_html=True)

            # Summary fields
            col_a, col_b = st.columns(2)
            with col_a:
                st.markdown(f"**🎯 TL;DR**\n\n{summary.get('tldr', 'N/A')}")
                st.markdown(f"**🔍 Problem**\n\n{summary.get('problem', 'N/A')}")
                st.markdown(f"**⚠️ Limitations**\n\n{summary.get('limitations', 'N/A')}")
            with col_b:
                st.markdown(f"**🔧 Method**\n\n{summary.get('method', 'N/A')}")
                st.markdown(f"**📊 Findings**\n\n{summary.get('findings', 'N/A')}")

            # Quotes
            st.markdown("**💬 Key Quotes**")
            for q in quotes:
                if "note" in q:
                    st.info(q["note"])
                else:
                    section = q.get("section", "")
                    position = q.get("page_or_position", "")
                    loc = section
                    if position:
                        loc += f" / {position}"
                    st.markdown(
                        f'<div class="quote-block">"{q.get("quote", "")}"<br>'
                        f'<small>— {loc}</small></div>',
                        unsafe_allow_html=True,
                    )

            # Citation
            st.markdown(f"**📝 Citation**\n\n`{citation}`")

    # References
    st.markdown("### 📚 References")
    for paper in papers:
        st.markdown(f"- {paper.get('citation_string', 'N/A')}")

    # Errors / notes
    if errors:
        with st.expander("⚠️ Notes & Warnings", expanded=False):
            for err in errors:
                st.warning(err)


# ── Main execution ────────────────────────────────────────────────────────────

if search_clicked and topic:
    from backend.graph import research_graph
    from backend.cache.cache import cache

    # Store topic in session for follow-up questions
    st.session_state["current_topic"] = topic
    st.session_state["rag_available"] = False

    # Check for cached results first
    cached_papers = cache.get("papers", topic)

    if cached_papers is not None:
        st.success("📦 Loaded from cache (previous search)")
        st.session_state["rag_available"] = True  # assume indexed from prior run
        render_results({
            "papers_completed": cached_papers,
            "synthesis": "*(Cached result — re-run search to regenerate synthesis)*",
            "errors": [],
        })
    else:
        start_time = time.time()

        with st.status("🔬 Researching...", expanded=True) as status:
            st.write("🧠 Generating search queries...")

            # Run the pipeline
            final_state = None
            for step in research_graph.stream(
                {"topic": topic, "retry_count": 0, "errors": []},
                stream_mode="updates",
            ):
                # Each step is {node_name: state_update}
                for node_name, update in step.items():
                    current_status = update.get("status", "")

                    if current_status == "queries_generated":
                        queries = update.get("search_queries", [])
                        st.write(f"🔎 Searching with {len(queries)} queries: {', '.join(queries)}")

                    elif current_status == "papers_retrieved":
                        papers = update.get("papers", [])
                        st.write(f"📄 Found {len(papers)} relevant papers")

                    elif current_status == "fulltext_fetched":
                        papers = update.get("papers_with_text", [])
                        full_count = sum(1 for p in papers if not p.get("abstract_only", True))
                        st.write(f"📥 Downloaded full text for {full_count}/{len(papers)} papers")

                    elif current_status == "summarized":
                        st.write("✅ Summaries generated")

                    elif current_status == "quotes_extracted":
                        st.write("💬 Quotes extracted and verified")

                    elif current_status == "rag_indexed":
                        chunk_count = update.get("rag_chunk_count", 0)
                        st.write(f"🧠 RAG index built — {chunk_count} chunks embedded")
                        st.session_state["rag_available"] = True

                    elif current_status == "rag_skipped":
                        st.write("⚠️ RAG indexing skipped (HF_API_KEY not set)")

                    elif current_status == "rag_error":
                        st.write("⚠️ RAG indexing encountered an error")

                    elif current_status == "complete":
                        final_state = update

                # Update the rolling state
                if final_state is None:
                    for node_name, update in step.items():
                        if "formatted_output" in update:
                            final_state = update

            elapsed = time.time() - start_time
            status.update(
                label=f"✅ Research complete in {elapsed:.1f}s",
                state="complete",
                expanded=False,
            )

        # Render results
        if final_state:
            render_results(final_state)
        else:
            st.error("Pipeline did not produce output. Check logs for errors.")

elif search_clicked and not topic:
    st.warning("Please enter a research topic.")

# ── Follow-up Q&A (RAG-powered) ──────────────────────────────────────────────

st.markdown("---")

current_topic = st.session_state.get("current_topic")
rag_available = st.session_state.get("rag_available", False)

if current_topic:
    st.markdown("### 💬 Ask Follow-up Questions")

    if rag_available:
        st.caption(
            f"Papers for **\"{current_topic}\"** are indexed. "
            "Ask any question — answers are grounded in the retrieved papers."
        )

        # Initialize chat history
        if "chat_history" not in st.session_state:
            st.session_state["chat_history"] = []

        # Display chat history
        for msg in st.session_state["chat_history"]:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                if msg.get("sources"):
                    with st.expander("📎 Sources", expanded=False):
                        for src in msg["sources"]:
                            st.markdown(
                                f"- **{src['title']}** — {src['section']} "
                                f"(relevance: {src['score']:.0%})"
                            )
                            st.caption(src["text"][:200] + "..." if len(src["text"]) > 200 else src["text"])

        # Chat input
        follow_up = st.chat_input("Ask about the papers...")

        if follow_up:
            # Show user message
            st.session_state["chat_history"].append({"role": "user", "content": follow_up})
            with st.chat_message("user"):
                st.markdown(follow_up)

            # Query RAG
            with st.chat_message("assistant"):
                with st.spinner("Searching papers..."):
                    from backend.rag.query import query_papers
                    result = query_papers(current_topic, follow_up)

                st.markdown(result["answer"])

                if result["sources"]:
                    with st.expander("📎 Sources", expanded=False):
                        for src in result["sources"]:
                            st.markdown(
                                f"- **{src['title']}** — {src['section']} "
                                f"(relevance: {src['score']:.0%})"
                            )
                            st.caption(
                                src["text"][:200] + "..." if len(src["text"]) > 200 else src["text"]
                            )

                # Save to history
                st.session_state["chat_history"].append({
                    "role": "assistant",
                    "content": result["answer"],
                    "sources": result["sources"],
                })
    else:
        st.info(
            "💡 Follow-up questions will be available after you run a search with "
            "`HF_API_KEY` set in your `.env` file. This enables RAG-powered Q&A "
            "over the retrieved papers."
        )

