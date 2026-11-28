# Drafter: an AI architectural planning assistant

Describe a plot and a brief in plain English. Drafter drafts several dimensioned 2D floor plans, including multi-storey homes on irregular plots, and lets you compare local LLMs side by side.

![Site plan](docs/site-plan.png)
![Ground floor](docs/ground-floor.png)
![First floor](docs/first-floor.png)

## What it does

- **Multi-storey plans** with a stair stacked over the same spot on every floor, and a hall corridor upstairs so every room is reachable.
- **Irregular plots**: per-edge setbacks on any polygon, with the building footprint fitted inside.
- **Drafting detail**: wall thickness, door swings, windows, kitchen counters and appliances, bathroom fixtures, rear garden door, dimensions, scale bar, and a dashed circulation path.
- **Rule checks** on every plan: minimum room areas and widths, proportions, light and ventilation, street-facing entry, circulation, requested adjacencies, hygiene. Failures are shown on the sheet.
- **Model picker** for free local models served by Ollama (Qwen3, Llama 3, Gemma 3, Mistral), all with identical instructions, for side-by-side comparison.
- Pencil-sketch intro and a drafting-board UI with floor tabs and SVG download.

## How it works

The LLM never draws. It only turns the conversation into a structured spec (plot, floors, rooms, adjacencies). A deterministic engine does the rest, so every plan is dimensionally exact.

```
chat -> RAG over design rules (ChromaDB) -> LLM fills a validated spec (Pydantic)
     -> plot geometry (Shapely): setbacks, footprint
     -> layout engine: tens of thousands of candidate layouts, scored by rule checks
     -> SVG sheets per option and floor
```

Why not an image generator? They draw plausible-looking plans with impossible geometry. Here, plans satisfy the rules by construction (entry in a street-facing band, en-suites carved out of their bedroom, stairs pinned) and the rest is searched and scored.

## Results (engine benchmark, no LLM involved)

`python eval/benchmark.py` runs 19 scenarios (1-storey 2BHK/3BHK, 2-storey, trapezoid and skewed plots).

| Metric | Result |
|---|---|
| Scenarios / plan options generated | 19 / 57 |
| Options with zero failed checks | 52 of 57 (91%) |
| Scenario errors | 0 |
| Median time per scenario (3 options, all floors) | 3.5 s |
| Rule-check types / room types with rules | 11 / 20 |

Many options still carry minor notes (for example a long, thin bathroom); the benchmark counts only hard failures as failed. Timings are from a development machine and vary.

## Quick start

Requires Python 3.12 and [Ollama](https://ollama.com).

```bash
ollama pull qwen3:8b
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app:app --port 8000
```

Open http://127.0.0.1:8000. Add `?intro` to replay the intro. More models: `ollama pull llama3.1:8b`, `gemma3:4b`, `mistral:7b`, then pick them in the dropdown.

**Docker:** `docker compose up --build -d` then `docker compose exec ollama ollama pull qwen3:8b`.

## Tests

```bash
python tests/test_planner.py     # 6 tests: stacking, reachability, footprints, storeys
python eval/benchmark.py         # engine benchmark
```

## Project structure

```
app.py        FastAPI: /api/chat, /api/models, static site
agent.py      RAG + structured extraction, per-model clients, retry on failed checks
planner.py    Project spec, multi-floor planning, site plan sheet
geometry.py   Shapely: per-edge setbacks, largest/requested footprint
engine.py     Layout search, rule checks, SVG drafting
kb/           Design rules knowledge base (starter values, verify against local code)
static/       Website (HTML, CSS, JS)
tests/, eval/ Tests and benchmark
```

## Limitations and roadmap

- Concept plans only. Rules are rules of thumb, not a building code; have a licensed architect review.
- Rooms are rectilinear; very concave plots are approximated.
- Planned: sketch and plan image input, 3D export (GLB/IFC), wet-room stacking, furniture.

## License

MIT
