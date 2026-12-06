# Technology Choices

The guiding constraint: one person should be able to run, read and extend the whole platform. That means a Python-only stack with no external services required and well-known libraries. Each choice below lists the alternatives considered and when to switch.

| Layer | Choice | Why | Alternatives and when to prefer them |
|---|---|---|---|
| Language | **Python 3.12+** | The data/ML ecosystem; one language from ingestion to UI | — |
| Data frames | **pandas** (raw text, object dtype) | Universal, rich string/date tooling, Excel I/O, what reviewers know | **Polars** or **DuckDB** for files larger than memory or 5–10× speed. The engine is the only place to change; the measured memory cost (≈14× CSV size) is the trigger |
| Numerics | **NumPy** | Boolean masks for the ledger; vectorised checks | — |
| ML | **scikit-learn** (`IsolationForest`, `RobustScaler`) | Unsupervised, no labels needed, explainable enough, fast on a 50k sample | PyOD (more detectors) or autoencoders if there are labelled anomalies; Isolation Forest is the standard baseline |
| Validation | **Own rule engine** (YAML + AST-sandboxed expressions) | Needs to drive the *scoring ledger* (evaluated/failed units per dimension), suggest rules automatically, explain each failure, and run on raw text | **Great Expectations** / **Pandera** / **Soda**: excellent for pipeline contracts, but their pass/fail model does not give per-unit ledgers or severity, and they add heavy dependencies. Rules export to GE could be added (see roadmap) |
| UI | **Streamlit** | Interactive data apps in pure Python; `st.navigation`, `data_editor`, chat, native theming | **Dash** for complex callback-driven dashboards; **React + FastAPI** for a multi-team product with authentication, fine-grained state and custom design. Streamlit's rerun model limits very complex interaction |
| Charts | **Plotly** | Interactive (hover, zoom), works in Streamlit, one template for a consistent style | Altair (declarative, lighter); ECharts for very large series |
| Persistence | **SQLAlchemy 2.0 ORM** + **SQLite** | No server for the default install; the same models run on PostgreSQL by changing one URL | **PostgreSQL** for concurrent users (WAL SQLite is fine for a single node); a warehouse table for portfolio-wide analytics |
| Reports | **ReportLab** (PDF), **XlsxWriter** (Excel) | Programmatic, no browser or LaTeX needed; XlsxWriter supports formats and charts | WeasyPrint (HTML → PDF) if a designer owns the template |
| LLM | **Anthropic Claude** via the official `anthropic` SDK | Strong instruction following for "answer only from this JSON"; prompt caching of the large context block; server-side fallback; typed errors map onto the offline mode | Any provider behind the same `DataQualityAssistant` interface; a local model for air-gapped sites |
| Config | Environment variables (+ optional `.env` via `python-dotenv`) | Twelve-factor; secrets never in files under version control | A secret manager in production (injected as environment variables) |
| Tests | **pytest**, **pytest-cov**, Streamlit **AppTest**, Node **Playwright** (screenshots) | AppTest renders every page headlessly in CI; Playwright verifies the real browser | — |

## Key design choices

**Raw text first.** `pd.read_csv(dtype=str)` keeps `"001"`, `" 3 "`, `"N/A"` and `"31/02/2024"` exactly as they arrived. A typed read would silently "fix" or drop exactly the defects the platform exists to find. Types are inferred and coerced in a separate, typed view used only by checks that need numbers or dates.

**Semantic types over physical types.** A column of strings can be an e-mail, a phone number, an identifier or a category. The inference combines value evidence with column-name hints. A pattern must match 60–90 % of values on its own (e-mail 60 %, date/phone 80 %, numeric 90 %), or only 30 % when the column name agrees (`email`, `*_date`, `phone`). This way a dirty column is still recognised by its intended type, in a deliberate order (e-mail → date → phone → national ID → identifier → numeric → boolean → name → categorical → text), because a date like `2024-01-02` also looks like a phone number.

**A ledger instead of counting issues.** Counting issues would reward splitting one problem into many. The ledger counts *units*, so the score is independent of how the checks are organised.

**Deterministic fallback for the assistant.** The assistant must not be the weak point. Offline mode answers the common questions (summary, why the score is low, what to fix first, columns, dimensions, anomalies, trend, cleaning) from the same JSON context, in English and Arabic. The LLM adds natural language; the facts come from the engine either way.
