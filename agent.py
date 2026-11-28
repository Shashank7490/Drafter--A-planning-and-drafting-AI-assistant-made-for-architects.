"""Agent: RAG context -> structured Project extraction -> geometry + engine -> verified summary.
Small local models are unreliable at free-form tool calling, so the flow is fixed in code."""
import glob, os, re
from functools import lru_cache
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_ollama import ChatOllama
from pydantic import BaseModel, Field
from engine import DESIGNS
from planner import Project, plan_project

SYSTEM = """You are Drafter, an architectural planning assistant. Read the conversation and fill in the structured output.

Set ready=true only when the plot size (width and depth, or its corner coordinates) and the building type are known. Otherwise set ready=false and put ONE short question in `question`. Do not ask about things you can assume.

When ready, fill `project`:
- Rectangular plot: plot_w and plot_d. Non-rectangular plot: plot_points = corner coordinates [x, y] in metres in order around the boundary (work them out from the user's side lengths and angles); street_edge = index of the edge (corner i to i+1) facing the street, if known.
- plot_w is the width along the street and plot_d the depth from the street back, exactly as the user says "W wide x D deep". storeys = number of floors the user asked for (1 for single-storey).
- floors: one entry per storey, ground floor first; each room appears on exactly one floor, never repeated; kitchen, living and dining go on the ground floor. Plan each floor separately with realistic target areas in m2 from the reference rules below. NEVER list stairs, they are added automatically. entry = the ground-floor room facing the street.
- Defaults if unstated: front setback 3, rear 2, sides 1.5 metres. If the user gives a building footprint, put it in building_w and building_d. On irregular plots the footprint is roughly half the plot area.
- Every floor uses the same footprint, so room areas on each floor should add up to roughly 85 percent of it (the engine adds stairs and a hall).
- Use unique room names. Use adjacent_to for rooms that must share a wall (en-suite bath with its bedroom, kitchen with dining).
- rear_door = name of the ground-floor room that opens to the rear garden, only if the user asks for a rear or back door. Prefer the kitchen or dining room, because the living room faces the street.
- NEVER ask for confirmation, offer options, or ask about room sizes or layout. Make reasonable assumptions and list them in `assumptions`. Only ask a question when plot size or building type is missing.
- If a message starts with [engine], the previous project failed: fix it accordingly.

Reference rules:
"""


class Turn(BaseModel):
    ready: bool = Field(description="True only when plot size and building type are known.")
    question: str = Field(default="", description="One short question for the user. Only when ready is false.")
    project: Project | None = Field(default=None, description="Only when ready is true.")


def _kb():
    docs = []
    for f in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb", "*.md"))):
        for ch in open(f, encoding="utf-8").read().split("\n## "):
            if ch.strip(): docs.append(Document(page_content=ch.strip(), metadata={"src": os.path.basename(f)}))
    return Chroma.from_documents(docs, HuggingFaceEmbeddings(model_name="BAAI/bge-small-en-v1.5"))


DB = _kb()
DEFAULT_MODEL = os.getenv("LLM", "qwen3:8b")


@lru_cache(maxsize=8)
def _llms(model):
    kw = {"reasoning": False} if model.startswith("qwen3") else {}   # only thinking models accept this flag
    llm = ChatOllama(model=model, temperature=0.2, **kw)
    return llm.with_structured_output(Turn), llm.with_structured_output(Project)


def get_project(msgs, force, model):
    extract, project_only = _llms(model)
    if not force:
        t = extract.invoke(msgs)
        if t and t.ready and t.project: return t.project, None
        if t and t.question: return None, t.question
    try: return project_only.invoke(msgs), None
    except Exception: return None, "I still need the plot size (width and depth in metres, or its corner coordinates) to start."


def _override(msgs, p):
    """Numbers the user typed explicitly beat the model's reading of them."""
    t = " ".join(m["content"] for m in msgs if m["role"] == "user" and not m["content"].startswith("[engine]")).lower(); n = r"(\d+(?:\.\d+)?)"
    w, d = re.findall(n + r"\s*(?:m|meters|metres)?\s*wide", t), re.findall(n + r"\s*(?:m|meters|metres)?\s*deep", t)
    if w and d and not p.plot_points: p.plot_w, p.plot_d = float(w[-1]), float(d[-1])
    f = re.findall(r"footprint[^.\n]*?" + n + r"\s*m?\s*[x\u00d7]\s*" + n, t)
    if f: p.building_w, p.building_d = float(f[-1][0]), float(f[-1][1])
    k = list(re.finditer(r"\b(single|one|two|three|four|double|[1-4])[- ]?stor", t))
    if k: p.storeys = {"single": 1, "one": 1, "1": 1, "two": 2, "double": 2, "2": 2, "three": 3, "3": 3, "four": 4, "4": 4}[k[-1].group(1)]
    return p


def _run(messages, model, sink):
    asked = sum(m["role"] == "assistant" for m in messages)
    q = " ".join(m["content"] for m in messages if m["role"] == "user")[-600:]
    ctx = "\n---\n".join(d.page_content for d in DB.similarity_search(q, k=5))
    msgs = [{"role": "system", "content": SYSTEM + ctx}] + messages
    best, err = None, ""
    for attempt in range(3):
        proj, ask = get_project(msgs, force=asked >= 1 or attempt > 0, model=model)
        if proj is None: return ask
        res = plan_project(_override(msgs, proj))
        if "error" in res:
            err = res["error"]
            msgs = msgs + [{"role": "user", "content": f"[engine] Project rejected: {err}. Fix it and try again."}]
            continue
        if best is None or res["hard"] < best[0]: best = (res["hard"], res, proj)
        if res["hard"] == 0: break
        fails = "; ".join(i for s in res["sheets"] for i in s["issues"] if i.startswith("[!]"))
        msgs = msgs + [{"role": "user", "content": f"[engine] Failures: {fails}. Adjust the rooms (fewer or smaller) and try again."}]
    if best is None:
        return f"I couldn't fit that programme ({err}). Try fewer rooms, smaller areas, or smaller setbacks."
    _, res, p = best
    sink.extend(res["sheets"])
    plot = f"{len(p.plot_points)}-corner plot" if p.plot_points else f"plot {p.plot_w:g} wide x {p.plot_d:g} deep"
    out = [f"Interpreted as: {plot}, {res['floors']} floor(s), building footprint {res['footprint'][0]:g} x {res['footprint'][1]:g} m. The first sheet is the site plan. If this is wrong, tell me what to correct."]
    out.append("Rooms - " + "; ".join(f"{k}: {', '.join(v)}" for k, v in res["rooms"].items()) + ("; hall and stair added automatically." if res["floors"] > 1 else "."))
    if res["notes"]: out.append("Adjusted: " + "; ".join(res["notes"]) + ". Check against your local bylaws.")
    for s in res["sheets"][1:]:
        out.append(f"{s['title']}: " + ("passes all checks" if not s["issues"] else "notes: " + "; ".join(s["issues"])))
    if p.assumptions: out.append("\nAssumptions: " + "; ".join(p.assumptions))
    out.append("\nConcept plans only, not structural or code-compliant drawings. Have a licensed architect check them against local bylaws; setbacks are defaults unless you gave yours.")
    return "\n".join(out)


def run(messages, model=None):
    """-> (reply text, sheets). Sheets are returned, not shared, so concurrent users never mix."""
    sink = []
    reply = _run(messages, model or DEFAULT_MODEL, sink)
    return reply, sink
