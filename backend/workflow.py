from typing import TypedDict, Any
from datetime import datetime
from zoneinfo import ZoneInfo
from langgraph.graph import StateGraph, START, END
from .agents import extract, safety_intent
from .retrieval import retrieve, is_question

CALL_OPENING = ("Hello, this is RepairFlow Home Repairs calling about your appliance repair visit. "
                "Press 1 to confirm, 2 to cancel, or 3 to reschedule. You can also describe your request.")


class State(TypedDict, total=False):
    event_id: str
    visit_id: str
    text: str
    intent: str
    hint: str
    details: dict
    evidence: dict | None
    error: str
    stages: list[str]
    result: dict
    resolve_id: str
    manual_action: str
    selected_slot_id: str
    customer_consent: bool


def calling_agent(state: State):
    text = state["text"].strip()
    key = text.lower()
    base = {"stages": ["calling"]}
    if state.get("manual_action"):
        action = state["manual_action"]
        if action in ("cancel", "confirm", "close"):
            return {**base, "intent": action}
        if action == "reschedule":
            return {**base, "hint": "reschedule", "intent": "extract"}
    if key in ("no answer", "unanswered"):
        return {**base, "intent": "unanswered"}
    if key == "2":
        return {**base, "intent": "cancel"}
    if key in ("1", "3"):
        return {**base, "hint": "confirm" if key == "1" else "reschedule", "intent": "extract"}
    if key.isdigit() or not key:
        return {**base, "intent": "retry"}
    if urgent := safety_intent(text):
        return {**base, "intent": urgent}
    return {**base, "intent": "extract"}


def detail_agent(state: State):
    stages = state["stages"] + ["detail"]
    try:
        if state["text"].strip() in ("1", "3"):
            # The keypad response starts the follow-up conversation.
            from .agents import Details
            details = Details(intent=state["hint"], language="en")
        else:
            details = extract(state["text"], state.get("hint"))
            if state.get("manual_action") == "reschedule":
                details = details.model_copy(update={"intent": "reschedule"})
        intent = details.intent
        # Safety and ambiguity rules also apply to model output.
        if safety := safety_intent(state["text"]):
            intent = safety
        if any(w in state["text"].lower() for w in ("not be home", "not home", "घर पर नहीं")):
            intent = "reschedule"
        if any(w in state["text"].lower() for w in ("maybe", "after lunch", "शायद")):
            intent = "ambiguous"
        if is_question(state["text"]) and intent not in ("urgent", "opt_out"):
            intent = "question"
        return {"stages": stages, "intent": intent, "details": details.model_dump()}
    except Exception as exc:
        return {"stages": stages, "intent": "error", "error": type(exc).__name__}


def decision_agent(state: State):
    from .scheduling import apply_decision
    stages = state["stages"] + ["decision"]
    evidence = retrieve(state["text"]) if state["intent"] == "question" else None
    result = apply_decision({**state, "stages": stages, "evidence": evidence})
    return {"stages": stages, "evidence": evidence, "result": result}


def human_handoff(state: State):
    return {"stages": state["stages"] + ["human_review"]}


def build_graph():
    graph = StateGraph(State)
    graph.add_node("calling", calling_agent)
    graph.add_node("detail", detail_agent)
    graph.add_node("decision", decision_agent)
    graph.add_node("human_review", human_handoff)
    graph.add_edge(START, "calling")
    graph.add_conditional_edges("calling", lambda s: "detail" if s["intent"] == "extract" else "decision",
                                {"detail": "detail", "decision": "decision"})
    graph.add_edge("detail", "decision")
    graph.add_conditional_edges("decision", lambda s: "human_review" if s["result"]["next_step"] == "human_review" else END,
                                {"human_review": "human_review", END: END})
    graph.add_edge("human_review", END)
    return graph.compile()


workflow = build_graph()
