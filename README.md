# Biome FM

**Manage files in two panes, and check every AI rename before it happens.**

Keyboard-driven, Total Commander-style dual-pane file manager in Python and Qt (PySide6), with file previews, ZIP and TAR browsing and Git status · tested on macOS, not verified on Windows or Linux · AI is optional · free, [MIT](#license)

[![The AI got one name wrong. You caught it. The Biome FM window has two panes. In Downloads, the photo IMG_2041.jpg keeps its name and the AI's guess, invoice-2041.jpg, is crossed out. In archive are two renamed files, invoice-0412.pdf and invoice-0509.pdf, with their old names below.](docs/assets/film.svg)](#say-no-to-a-bad-name)

Illustration with a prepared AI reply. Your model may suggest other names. [See exactly what the AI receives](#say-no-to-a-bad-name).

[Quick start](#quick-start) · [Limits](#know-this-before-you-use-real-files) · [Keyboard shortcuts](docs/keyboard-shortcuts.md) · [Changelog](CHANGELOG.md)

## Quick Start

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/), which downloads the right Python for you. The first install downloads about 450 MB, mostly Qt. You do not need an AI account.

**1. Install.** Biome FM is not on PyPI, so install this tested commit from GitHub:

```sh
uv tool install git+https://github.com/german-krasnikov/biome-fm@ccf881bd3d
```

**2. Make a practice folder and start.** There is [no undo](#know-this-before-you-use-real-files), so do not begin with real files. In a macOS or Linux shell:

```sh
mkdir -p ~/biome-demo/archive
touch ~/biome-demo/"Invoice 0412 FINAL (2).pdf"
touch ~/biome-demo/"invoice_0509 copy.pdf" ~/biome-demo/IMG_2041.jpg
biome-fm
```

If you see `command not found`, uv's folder is not on your `PATH`. Run `uv tool update-shell` and open a new terminal.

**3. Copy a file to the other pane.** Both panes open in your home folder.

1. On the left, select `biome-demo` and press `Enter`.
2. Press `Tab`. On the right, open `biome-demo`, then `archive`. Press `Tab` to go back.
3. Select `Invoice 0412 FINAL (2).pdf` and press `F5`, or click **F5 Copy** at the bottom. On a Mac laptop, function keys may need `Fn`.
4. Press `Enter` for **OK**, check the path, then press `Enter` again for **Copy**.

**Result:** the file is listed in both panes. `F6` moves instead of copying.

To remove the app, run `uv tool uninstall biome-fm`. Your settings stay on disk.

## What You Can Do Without AI

On a Mac, press `⌘` where this page says `Ctrl`. Most keys are in [keyboard shortcuts](docs/keyboard-shortcuts.md), but its `y` sequences and `Ctrl+Shift+Y` do nothing in this version.

- **Copy with a check.** Press `F5` and tick **Verify checksum after copy**. For local files, Biome FM compares SHA-256 and reports a mismatch as an error.
- **Look inside without opening.** Press `F3` to preview code, Markdown, CSV and JSON. Press `Enter` to open a ZIP or TAR like a folder, then copy single files out with `F5`.
- **See Git status beside your files.** Changed files get a colored bar and name. If `cm` is installed, Unity Version Control (Plastic SCM) opens in its own window from the **Tools** menu. We have not tested that window.
- **Rename many files at once.** Mark two or more, right-click and choose **Batch Rename...** for find and replace, or regex, with a live preview.
- **Find by name.** Press `Ctrl+P` for commands and `Ctrl+Shift+P` for files in the current folder and up to four levels below.
- **Compare two folders before you sync.** Choose **Tools > Synchronize Directories** and press a **Preview** button. It covers the top level only, even with **Include subdirectories** ticked.

## Let an AI Suggest Names

AI is optional, and most routes need one extra package. Pick your row:

| You have | Do this |
|---|---|
| Claude Code CLI on your `PATH` | Nothing to add |
| Anthropic API key | Reinstall with `--with anthropic`, set `ANTHROPIC_API_KEY`, then change the model as shown below |
| OpenAI API key | Reinstall with `--with openai`, set `OPENAI_API_KEY`. OpenAI [retires](https://developers.openai.com/api/docs/deprecations) the default model, `gpt-4o`, on January 14, 2027 |
| Ollama with `llama3.2` | Reinstall with `--with httpx` |

We tested these routes with simulated replies, not with the live services. For an Anthropic key, reinstall like this:

```sh
uv tool install --with anthropic git+https://github.com/german-krasnikov/biome-fm@ccf881bd3d
```

To keep several providers, name them all in one command: `--with anthropic --with openai`. Then choose one in the AI panel (`F10`).

**Restart Biome FM** from the terminal that has your key or CLI. With an Anthropic key, change the model once, because the default was [retired on June 15, 2026](https://platform.claude.com/docs/en/about-claude/model-deprecations): press `F10`, pick `claude-haiku-4-5-20251001` and press `F10` again.

Open `biome-demo` on the left and its `archive` folder on the right:

1. Select `IMG_2041.jpg` and press `Shift+Down` three times. All three files are marked.
2. Right-click and choose **AI Rename Suggestions…** from the menu.
3. The columns open narrow, so drag their borders until you can read each full name.
4. Untick every name you do not want, here the one for the photo. Press **OK**.
5. To move the two renamed files, select `IMG_2041.jpg` and press `Shift+Down` three times again. That unmarks the photo and marks the PDFs. Press `F6` and confirm both dialogs.

**If you see "No suggestions available",** no provider answered with a plain list. Some models wrap the list in extra text, which this version does not accept. Try again or choose another model.

## Say No to a Bad Name

The AI sees names, not pictures, so it can call a photo an invoice. You see its guess next to the original before anything is renamed.

![Biome FM sends file names from your folder to your AI. Three suggestions come back to a gate called You decide. You untick the wrong one. Only the two ticked names reach your folder: 2 renamed, 1 kept.](docs/assets/how-it-works.svg)

1. Biome FM sends the names of the marked files to the AI you connected, not their contents.
2. The suggestions come back as a table. Each suggested name starts ticked, so untick what you do not want.
3. **OK** renames the ticked files only. If a new name already exists, the rename stops there: the files after it keep their old names, and no message appears.

There is no undo, so read the table first. We ran this example through the app with a prepared AI reply.

**This is all Biome FM sends for a rename:** one instruction and the file names. No folder path, no contents.

```text
Suggest better, more descriptive filenames for these files.
Return a JSON array of strings, same length as input.
Use null to keep the original name.
Input: ["IMG_2041.jpg", "Invoice 0412 FINAL (2).pdf", "invoice_0509 copy.pdf"]
Return ONLY the JSON array.
```

The AI chat sends more: the folder path, the name under the cursor, your earlier messages and what you attach. The **AI ✨** button in the preview sends the text of the file. A CLI such as Claude Code may add its own context.

<details>
<summary>What the illustration leaves out</summary>

- `F6` first asks for the destination, then shows the confirm dialog. Only the second one is drawn.
- Before `F6`, you unmark the photo and mark the two PDFs.
- The real table opens smaller and cuts long names until you widen its columns.
- The real window has a menu bar, a command line, more columns and darker file colors. Paths are shortened to `~`.

</details>

## Know This Before You Use Real Files

Biome FM 0.36.0 is an early version. These points can cost you files:

- **No undo** for copy, move, rename or delete.
- **Installed before December 25, 2026?** Run the install command again. The release v0.36.0 deletes a file for good if you press `F6` with both panes in one folder and choose **Overwrite**.
- **Move a folder onto one with the same name.** **Overwrite** (preselected) replaces the whole folder, so files that exist only in the old one are deleted. Choose **Skip** or **Rename**.
- **Sync.** **Sync →** and **← Sync** overwrite files of a different size at once, newer ones too. With **Delete files not in source** ticked, they also delete for good without asking.
- **Extract Here**, **Compress** and **New File** overwrite an existing file of the same name without asking.
- **Built-in editor (`F4`).** Saving rewrites the file as UTF-8 text and resets its permissions. Do not save binary files or scripts with it.
- **Duplicate finder.** **Delete Duplicates** deletes every match but the first for good, without asking. A symlink counts as a match, so it can keep the link and delete the real file.
- **Delete.** The forward `Delete` key (`Fn`+`Delete` on a Mac laptop) uses the system trash without asking. `F8` and `Shift+Delete` ask, then delete for good.

These parts are limited or broken:

- **SFTP** does not connect: it rejects every host.
- **Moving, renaming or deleting a ZIP or TAR file** fails with "read-only". Copying it works.
- **Copying a folder out of a ZIP** fails. Single files work.
- **Image previews.** With `F3`, many JPEG photos show as hex code. `F11` opens the picture very small: press `→`, then `←` to enlarge it.
- **Typing an operation as a sentence** (`Ctrl+Shift+N`) needs exact file names and an existing folder inside the current one. A pattern such as `*.pdf` does nothing, and no message appears.
- **The AI chat only talks.** It cannot move, rename or delete files through Biome FM. A CLI such as Claude Code follows its own permissions.

## When Another Tool Fits Better

Choose Biome FM if you want a two-pane file manager in Python that you can read and change, and a tick box for every name the AI suggests. The others, checked December 25, 2026, from their own pages:

- Choose [Double Commander](https://github.com/doublecmd/doublecmd) for ready-made packages on Windows, Linux and macOS, and for Total Commander plugins.
- Choose [XeFM](https://github.com/crftwr/xefm) for a Python two-pane file manager with an agent that acts on files after your OK.
- Choose [AI File Sorter](https://github.com/hyperfield/ai-file-sorter) to sort a messy folder with AI, with dry run and undo.

## Documentation

[Keyboard shortcuts](docs/keyboard-shortcuts.md) · [Changelog](CHANGELOG.md) · [Write a plugin in Python](AI/plugins.md) · [Maintainer guide](AI/README.md)

## Contributing

Bug reports and pull requests are welcome. Open an [issue](https://github.com/german-krasnikov/biome-fm/issues) before a large change.

To run from source, clone the repository, then use `uv sync --extra dev` and `uv run biome-fm`. The [maintainer guide](AI/README.md) has the test commands and the code map.

## More from Biome

| Repository | What it does |
|---|---|
| [unity-biome-mcp](https://github.com/german-krasnikov/unity-biome-mcp) | Edit and playtest an open Unity project from an AI client, a terminal or a chat in the editor |
| [biome-godot-mcp](https://github.com/german-krasnikov/biome-godot-mcp) | Inspect and edit an open Godot .NET scene from a terminal |
| [biome-cocos-mcp](https://github.com/german-krasnikov/biome-cocos-mcp) | Edit Cocos Creator scenes and assets from an MCP client or a terminal |
| [biome-html](https://github.com/german-krasnikov/biome-html) | Play the browser games built with these engines |
| [biome-mcp](https://github.com/german-krasnikov/biome-mcp) | The Python framework under these servers |

## License

MIT, declared in [`pyproject.toml`](pyproject.toml). The repository has no LICENSE file yet.
