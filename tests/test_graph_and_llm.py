"""Graph assembly + message-text helper (build spec §2)."""

from specforge.graph import build_graph
from specforge.llm import message_text


def test_graph_compiles_with_all_nodes():
    g = build_graph()
    nodes = set(g.get_graph().nodes)
    expected = {
        "retrieve", "generate_research_query", "deep_research", "draft",
        "judge", "revise", "human_approval", "finalize",
    }
    assert expected <= nodes


def test_graph_has_both_conditional_routers():
    g = build_graph()
    edges = g.get_graph().edges
    targets = {(e.source, e.target) for e in edges}
    # revise back-edge and both router destinations exist.
    assert ("revise", "judge") in targets
    assert ("judge", "revise") in targets
    assert ("judge", "human_approval") in targets
    assert ("human_approval", "finalize") in targets


def test_message_text_from_plain_string():
    class R:
        content = "hello"

    assert message_text(R()) == "hello"


def test_message_text_from_thinking_blocks():
    class R:
        content = [
            {"type": "thinking", "thinking": "hmm"},
            {"type": "text", "text": "the answer"},
        ]

    assert message_text(R()) == "the answer"  # thinking block dropped


def test_message_text_handles_str_blocks():
    class R:
        content = ["a", {"type": "text", "text": "b"}]

    assert message_text(R()) == "ab"
