from types import SimpleNamespace

import pytest

from essayist import tools


class FakeSandbox:
    def __init__(self, result):
        self.result = result
        self.commands = []

    async def write_file(self, name, content):
        return "/tmp/essayist_runtime.py"

    async def execute(self, command, **kwargs):
        self.commands.append(command)
        return self.result


def make_context(result):
    return SimpleNamespace(sandbox=FakeSandbox(result))


@pytest.mark.asyncio
async def test_run_runtime_decodes_json_result():
    context = make_context(SimpleNamespace(exit_code=0, stdout='{"ok": true}', stderr=""))
    result = await tools.run_runtime(context, "list_sources", {})
    assert result == {"ok": True}
    assert "list_sources" in context.sandbox.commands[0]


@pytest.mark.asyncio
async def test_run_runtime_surfaces_helper_error():
    context = make_context(
        SimpleNamespace(exit_code=1, stdout='{"error": "missing PDF"}', stderr="")
    )
    with pytest.raises(Exception, match="missing PDF"):
        await tools.run_runtime(context, "find_publication_pdf", {"title": "Missing"})


def test_review_essay_tool_returns_analysis():
    result = tools.review_essay("A draft with no references.")
    assert result["has_references"] is False
