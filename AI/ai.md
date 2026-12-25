# AI features

Paths without a leading folder are under `src/biome_fm/`. Index: [README.md](README.md).

No provider receives tools from Biome FM. A reply is text. Files change only through the sentence dialog and rename
suggestions, both after your confirmation. A CLI backend is the exception: see [CLI backends](#cli-backends).

## Providers

`ai/provider.py` `make_providers` builds the list and swallows `ImportError`.

| Id | Listed when | Class |
|---|---|---|
| `claude` | a key exists and `anthropic` imports | `ai/claude_provider.py` |
| `openai` | a key exists and `openai` imports | `ai/openai_provider.py` |
| `ollama` | `httpx` imports (the server is not checked) | `ai/ollama_provider.py` |
| `claude-code` | `claude` is on `PATH` | `ai/cli/cli_provider.py` |
| `codex` | `codex` is on `PATH` | same |
| `opencode` | `opencode` is on `PATH` | same |

With nothing available the list is `none`. `anthropic`, `openai` and `httpx` are not dependencies. From a checkout:

```sh
uv run --with anthropic --with openai --with httpx biome-fm
```

The `ai` extra brings `anthropic` (and `httpx` through the locked version) but not `openai`. It also installs
`sentence-transformers` and `chromadb`, which nothing imports. With `uv tool install`, add each library with `--with`;
`anthropic` alone does not bring `httpx`.

Key lookup: OS keyring, then `config.toml`, then `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`. The selected provider and model
are saved in `Config` (`app.py` `_AI_MODEL_FIELDS`). Model lists are class attributes and `BackendDef.models`.

## Chat

F10 or Ctrl+I. `views/ai_chat_panel.py` → `presenters/ai_presenter.py` `AIPresenter`.

- Sent: a system line with the pane folder and **the name under the cursor**, the history, and dropped attachments.
- Limits: 10 attachments, text cut at 100,000 bytes each, a dropped folder lists 200 entries, 40 history messages.
- Image attachments work with the `claude` API provider only.
- A reply with a `bash` or `sh` block adds a "Click to review" link. It opens the sentence dialog with the first block as
  text. Nothing runs a command from a reply.
- A file path in a reply opens in the other pane.
- Cancel, Clear and a new message raise an epoch counter, so late tokens are dropped.

## Sentence dialog

Ctrl+Shift+N. `views/nl_ops_dialog.py`, `presenters/nl_ops_presenter.py`, `app.py` `_nl_dispatch`.

1. The prompt holds the pane folder and your sentence. **No file list, sizes or dates.**
2. The reply must be one JSON object with `description`, `op` (`copy`, `move`, `delete`, `mkdir`), `sources`,
   `destination`. A code fence around it is stripped.
3. Paths that resolve outside the pane folder are dropped. So is a destination in the other pane, unless it is inside.
   A dropped destination is not an error: copy and move then target the pane folder, so a file from a subfolder moves up
   into it. A source `.` is the pane folder itself: copy and move skip it, delete removes the whole folder after the
   confirm dialog.
4. The dialog shows the plan. Execute opens the usual confirm dialog for copy, move and delete.

A wildcard or a description such as "all PDFs" yields a plan that does nothing, without a message. A missing destination
folder is created when the source is a folder; a file source fails. `mkdir` uses only the last part of the path.

## Rename suggestions

Context menu, "AI Rename Suggestions…". `presenters/ai_rename_presenter.py` `suggest_renames`,
`views/ai_rename_dialog.py`.

- Sent: the marked names (or the name under the cursor) and a fixed instruction. No path, no contents.
- The reply must be a bare JSON array. A fenced or chatty reply shows "No suggestions available".
- Every suggested row arrives ticked. OK renames the ticked rows one by one through `ManagerPresenter.rename`.
- A name that already exists raises `FileExistsError`: the remaining rows are not renamed and no message appears.
- There is no undo.

## Other entry points

- AI Actions, "Ask AI…" (`views/ai_context_dialog.py`): sends the names and lists suggested labels you can copy.
- "AI ✨" in the preview panel: sends up to 100,000 bytes of the file and asks for a summary. The contents become part of
  the chat history and are sent again with later messages until you clear it or they drop out of it.
- The other AI Actions entries (`ai/context_actions.py`) use no AI. Lint, Compile, Convert, Export, Format and Validate
  only open the file; Run opens a terminal.

## CLI backends

`ai/cli/backend_def.py` starts your own tool as a subprocess. The prompt, with the history, travels in the arguments.

| Id | Command |
|---|---|
| `claude-code` | `claude -p`, `--output-format stream-json --verbose` |
| `codex` | `codex --model` |
| `opencode` | `opencode run` |

- The process starts in Biome FM's working directory, not the pane folder. Biome FM passes no permission flags, so the
  tool's own settings decide what it may read and change.
- `codex` is called without a non-interactive subcommand although its parser expects JSON lines. Treat `codex` and
  `opencode` as unverified.
- Logs: `~/.biome-fm/ai.log` (rotated at about 1 MB) and `ai_stderr.log` (not rotated). Importing the module creates the
  folder.

## Client configuration

`biome-fm configure` and `uninstall` (`cli/`) edit the MCP settings of AI clients; `doctor` reads them. **Biome FM has no
MCP server.** The written entry runs `uvx biome-fm` (or the local script), which opens the window or fails to resolve.
For JSON clients `configure` also fails when the settings folder does not exist. Do not document it as a feature.
