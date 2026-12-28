# Essayist Research Agent

A Mistral Agents SDK agent for collecting academic PDFs, tracking sources in a persistent Studio Library, and drafting and revising APA-cited sociology or psychology essays through conversational chat.

## Workflow

The agent asks for a publication list and PDF uploads, distinguishes current-chat uploads from historical Library documents, and repeats the upload phase until you say you are finished. With your approval, it makes at most two web-search attempts per missing publication and reports anything still missing.

Before drafting, it asks for the essay language and target size. It uses APA citations, requires approval for additional references, and may omit up to 30% of the supplied publications without presenting unread sources as evidence. Follow-up suggestions are applied when suitable and challenged when inappropriate.

The final review is heuristic: it checks citation structure, repeated sentences, and formulaic language, and includes an AI-use disclosure. It is not a guaranteed plagiarism or AI-detector result.

## Components

- `essayist`: the Agents SDK agent defined in `src/essayist/agent.py` and exported by `main.py`.
- `essayist-sources`: a persistent Mistral Library created on demand by the sandbox tools.
- `MistralSandbox`: PDF download, extraction, and session-user Mistral API access through `MistralApiBinding`.
- `find_publication_pdf`: approval-gated online retrieval with a two-attempt limit.

## Development

```bash
uv sync
uv run pytest -q
uv run ruff check .
```

The tests cover Library persistence, duplicate detection, source retrieval, safe URL handling, the two-attempt limit, essay review, and agent configuration.

## Deployment

Managed deployment requires pay-as-you-go or Enterprise, a GitHub repository readable by the Mistral GitHub App, and workspace roles with Workflows access and Mistral Cloud User (`cloud_user`).

Push the project, then run:

```bash
mistral agents deploy
```

The deployment prints a Vibe Code Web managed-agent link. You can also chat with it from a terminal:

```bash
mistral agents chat essayist
```

No API key or connector token is stored in the repository. The sandbox receives session-user API access through the SDK binding.
