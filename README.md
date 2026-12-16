# 🔬 Multi-Agent Research Assistant

An autonomous multi-agent research assistant powered by **LangGraph**, **Groq (Llama-3.1)**, and **Chroma Cloud RAG**, featuring an interactive **Streamlit** UI.

The assistant takes any research topic, fetches academic papers from **arXiv**, **Semantic Scholar**, and **CrossRef**, extracts full texts, synthesizes cross-paper insights, verifies quotes, indexes documents into Chroma Cloud, and enables interactive follow-up Q&A.

---

## 🏗️ Architecture

```mermaid
flowchart TD
    Start([User Topic]) --> Orchestrator[1. Orchestrator Agent<br/>Generates 2-4 Search Queries]
    Orchestrator --> Retrieval[2. Retrieval Agent<br/>arXiv + Semantic Scholar + CrossRef<br/>Deduplication & Ranking]
    Retrieval -->|Insufficient Papers & Retries Left| Retry[Increment Retry Count]
    Retry --> Orchestrator
    Retrieval -->|Sufficient Papers| Fulltext[3. Full-Text Fetch Agent<br/>PDF Download & Section Parsing]
    
    subgraph Parallel Execution
        Fulltext --> Summarizer[4a. Summarizer Agent<br/>Per-Paper TL;DR + Synthesis]
        Summarizer --> QuoteExtractor[4b. Quote Extractor<br/>Exact Verbatim Substring Verification]
        Fulltext --> RAGIndexer[4c. RAG Indexer<br/>Chunking + HF BGE Embeddings]
        RAGIndexer --> ChromaCloud[(Chroma Cloud<br/>Vector Store)]
    end
    
    QuoteExtractor --> Merge[Merge Branches]
    ChromaCloud --> Merge
    Merge --> Formatter[5. Formatter Agent<br/>APA Citations & Markdown Report]
    Formatter --> Finish([Interactive Streamlit UI & RAG Chat])
```

---

## 🚀 Quick Start

### 1. Clone & Install Dependencies

```bash
git clone https://github.com/<your-username>/multi-agent-research-assistant.git
cd multi-agent-research-assistant
pip install -r requirements.txt
```

### 2. Configure Environment Keys

Create a `.env` file based on `.env.example`:

```bash
# Windows PowerShell
copy .env.example .env

# Linux / macOS
cp .env.example .env
```

Populate your keys in `.env`:

```ini
# Required: LLM & Reasoning (free tier available at https://console.groq.com)
GROQ_API_KEY=gsk_...

# Required: Vector Embeddings (free token at https://huggingface.co/settings/tokens)
HF_API_KEY=hf_...

# Required: Cloud Vector Database (from https://trychroma.com)
CHROMA_API_KEY=ck-...
CHROMA_TENANT=your_tenant_id_or_default
CHROMA_DATABASE=your_database_name
```

### 3. Launch the Application

Start the Streamlit interface using the root launcher:

```bash
python main.py
```

*(Alternatively, run directly via `python -m streamlit run frontend/app.py`)*

### 4. CLI Research Run (Optional)

To run a headless research task directly in your terminal:

```bash
python main.py --topic "Retrieval Augmented Generation"
```

### 5. Automated Pipeline Smoke Test

Validate the full agent handoff loop and verification logic:

```bash
python test_pipeline.py
```

---

## 📂 Project Structure

```
├── main.py                     # Unified entry point (CLI launcher & UI runner)
├── requirements.txt            # Python dependencies
├── test_pipeline.py            # End-to-end integration & validation test
├── .env.example                # Environment variables template
├── .gitignore                  # Git ignore rules for keys, caches & venvs
│
├── frontend/                   # 🖥️ Presentation Layer
│   ├── __init__.py
│   └── app.py                  # Streamlit UI, status tracker, paper cards & Q&A chat
│
└── backend/                    # Application entry points
    └── research.py

llm/                    # ⚙️ Core Research Engine
    ├── __init__.py
    ├── config.py               # Centralized configuration & environment loader
    ├── state.py                # LangGraph ResearchState TypedDict schema
    ├── graph.py                # LangGraph StateGraph orchestration & parallel edges
    │
    ├── agents/                 # 🤖 Autonomous Agents
    │   ├── __init__.py
    │   ├── orchestrator.py     # Query formulation & strategy planning
    │   ├── retrieval.py        # Multi-source paper search & deduplication
    │   ├── fulltext.py         # PDF downloading & text extraction
    │   ├── summarizer.py       # Paper summaries & cross-paper synthesis
    │   ├── quote_extractor.py  # Verbatim quote extraction with strict verification
    │   └── formatter.py        # APA citation builder & final report assembly
    │
    ├── rag/                    # 📚 RAG & Semantic Search
    │   ├── __init__.py
    │   ├── indexer.py          # Document chunking, HF embeddings & Chroma Cloud ingestion
    │   └── query.py            # Context retrieval & follow-up Q&A with dynamic size guards
    │
    └── cache/                  # 💾 Caching Subsystem
        ├── __init__.py
        └── cache.py            # SQLite caching layer for API calls, parsed PDFs, & reports
```

---

## ⚡ Key Capabilities

- **Parallel Fan-Out Execution**: LangGraph executes summarization and Chroma Cloud RAG indexing simultaneously, minimizing execution time.
- **Zero Local Model Compute**: Embeddings use Hugging Face Inference API (`bge-small-en-v1.5`), reasoning uses Groq LLM, and vector storage runs on Chroma Cloud.
- **Strict Anti-Hallucination Guardrails**: Quotes extracted from papers are verified via exact substring checks against the original extracted paper text.
- **Resilient API Handling**: Built-in exponential backoff retry mechanisms navigate Groq TPM limits, and payload truncation guards prevent RAG context overflow errors.
- **SQLite Performance Cache**: Caches raw API queries, downloads, and parsed PDFs locally (`research_cache.db`) to conserve API tokens and accelerate repeat queries.
