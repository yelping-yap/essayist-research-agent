from essayist.agent import agent
from essayist.instructions import INSTRUCTIONS


def test_agent_has_stable_name_and_workflow_instructions():
    assert agent.name == "essayist"
    assert agent.instructions == INSTRUCTIONS
    assert "two web-search attempts" in INSTRUCTIONS
    assert "30%" in INSTRUCTIONS
    assert "AI-use disclosure" in INSTRUCTIONS


def test_online_pdf_tool_requires_approval():
    policy = agent.permission_policy
    assert policy.default == "allow"
    assert any(
        rule.decision == "ask" and "client.find_publication_pdf" in rule.tools
        for rule in policy.rules
    )
