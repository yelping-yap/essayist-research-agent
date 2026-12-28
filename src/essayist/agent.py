from mistralai import agents

from essayist.instructions import INSTRUCTIONS
from essayist.tools import (
    find_publication_pdf,
    ingest_uploads,
    list_sources,
    read_source,
    review_essay,
    search_sources,
)

agent = agents.Agent(
    model="mistral-large-4",
    name="essayist",
    description=(
        "Collect academic PDFs and write source-grounded, APA-cited sociology "
        "and psychology essays."
    ),
    instructions=INSTRUCTIONS,
    tools=[
        list_sources,
        ingest_uploads,
        search_sources,
        read_source,
        find_publication_pdf,
        review_essay,
    ],
    environment=agents.MistralSandbox(
        network=agents.Network.all(),
        header_bindings=[agents.MistralApiBinding()],
    ),
    permission_mode="auto",
    tool_errors="show",
    permission_policy=agents.PermissionPolicy(
        default="allow",
        rules=(agents.PermissionRule(tools=["client.find_publication_pdf"], decision="ask"),),
    ),
    file_uploads=True,
    max_iterations=80,
    temperature=0.2,
)
