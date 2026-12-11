# Prompt Forge Harness

Use a model to decide **whether an idea is worth pursuing**, keep a record of the decision, and leave with one standalone prompt. The harness saves the conversation in a local SQLite file. You can challenge an assumption in one model and finish the prompt with another.

Use the [Prompt Forge skill](https://github.com/HarryBurd33/prompt-forge/releases/tag/v0.6.0) for an interview inside one chat. Use this harness when you want a portable decision record, a repeatable review, or a final prompt you can export after changing models.

## Start here

You need Python 3.10 or newer. Download or clone this repository, open a terminal in its folder, and run `python -m prompt_forge_harness --help`. On Windows, `py` can stand in for `python`. The harness runs from this checkout with the Python standard library. To use the shorter `prompt-forge` command from another directory, create and activate a virtual environment first, then run `python -m pip install .` from the checkout. To build a transferable wheel from this version, run `python -m pip wheel --no-deps --wheel-dir dist .`. Install it with `python -m pip install --no-deps dist/prompt_forge_harness-0.1.1-py3-none-any.whl`. Check that `prompt-forge --version` prints `0.1.1` before relying on the new file protections.

| Where you want to work | What to use |
| --- | --- |
| ChatGPT, Claude chat, Gemini chat, Kimi, Qwen Chat, or any instruction-following chat | [Copy and paste](#use-an-existing-chat-account). Your existing chat account supplies the model. |
| A local open-weight model in Ollama | [Interactive terminal](#use-a-local-model). Choose an installed model tag. |
| A local llama.cpp, LM Studio, or vLLM server | [Local API](#use-a-local-model). Supply the model name and its OpenAI-compatible API prefix. |
| A hosted Chat Completions or Anthropic Messages API | [Hosted adapters](#use-a-hosted-api). Use your own API access and authorized spending limit. |
| A Lenovo running a local model | [Lenovo setup and acceptance check](docs/lenovo.md). Includes the exact model file. |

## Use an existing chat account

1. Start in a terminal. Pick an example below or substitute your own idea.

   ```sh
   python -m prompt_forge_harness start "Our volunteers lose time finding the key to the tool cabinet. I want to build a searchable tool catalog. Help me decide whether to do it."
   ```

2. Copy the **entire printed message** into a chat. It contains your idea, the current turn ID and the format the harness can read. Expect the model to return JSON. Save the one JSON object, either raw or inside a single JSON code fence, in a UTF-8 text file named `reply.json`, then run:

   ```sh
   python -m prompt_forge_harness import reply.json
   ```

   The terminal displays the case for the idea, the strongest credible objection, a simpler alternative, a provisional recommendation, conditions for dropping or reconsidering it, and one question. With only a goal to go on, the model can ask what problem you are seeing. In the cabinet example, a catalog could help locate tools while doing little for a volunteer locked out of the room.

3. Tell the harness what you learned or decided. For example, these volunteers can locate the tools once the room is open:

   ```sh
   python -m prompt_forge_harness decide revise "Test a staffed key handoff for two weeks. Track whether volunteers can access the cabinet before their shift."
   ```

   Paste the new printed message into the same chat **or a fresh chat in a different product**. Save and import that reply as in step 2. You can type ordinary feedback with `reply "…"`, accept the original approach with `decide keep "reason"`, or stop immediately with `decide drop "reason"`.

4. Finalize whenever you want the prompt, including before a model answers an earlier question:

   ```sh
   python -m prompt_forge_harness finalize "The receiving assistant should turn the results into an Excel workbook named Shift.xlsx for the incoming shift lead."
   ```

   Paste that request into your chosen chat and import its answer. This turn accepts one standalone prompt. Export it as plain UTF-8 text:

   ```sh
   python -m prompt_forge_harness export --out prompt.txt
   ```

   Give that prompt to a tool-capable assistant when you want the workbook created. For an immediate first draft, start a **new** session with `start --draft "your brief"`.

## Use a local model

If you already have Ollama running, list your installed models with `ollama list`. Replace the example tag below with one you have. Run the command in a new working directory with the installed command, or use a separate session path as shown from the checkout:

```sh
python -m prompt_forge_harness --session local.sqlite3 chat --provider ollama --model gemma3:4b
```

Enter your idea when prompted. Read the objection and answer in your own words. Use `/draft`, `/finalize`, `/drop`, or `/quit`. Run the same command again to resume. After finalization, export with `python -m prompt_forge_harness --session local.sqlite3 export --out prompt.txt`. [Ollama chat API](https://docs.ollama.com/api/chat)

For a running OpenAI-compatible server, choose the model identifier advertised by the server and supply its API prefix:

```sh
python -m prompt_forge_harness --session local.sqlite3 chat --provider openai-compatible --base-url http://127.0.0.1:8080/v1 --model YOUR_LOCAL_MODEL
```

To switch providers for a single pending turn, run `run` with the new provider's flags in the same session. The receiving model gets the local conversation, including your corrections. If a small model cannot produce the requested JSON, the turn stays pending. Use `request --out request.txt` and paste it into another model, then import its reply.

## Use a hosted API

A chat subscription and a hosted API can have different billing arrangements. Each `run` sends one pending request with its conversation to the URL you select. Confirm the service's price and your budget before running it. Keys come from the environment variable you name. Remote HTTPS calls require `--allow-remote`. The harness does not choose a paid fallback or switch accounts.

| API | Provider flag | Base URL | Credential variable example |
| --- | --- | --- | --- |
| OpenAI Chat Completions | `openai-compatible` | `https://api.openai.com/v1` | `OPENAI_API_KEY` |
| Google Gemini OpenAI-compatible endpoint | `openai-compatible` | `https://generativelanguage.googleapis.com/v1beta/openai` | `GEMINI_API_KEY` |
| Anthropic Messages | `anthropic` | `https://api.anthropic.com` | `ANTHROPIC_API_KEY` |

With a pending turn, replace `YOUR_MODEL_ID` with a chat model enabled on your account. This example uses an existing environment variable:

```sh
python -m prompt_forge_harness run --provider anthropic --model YOUR_MODEL_ID --api-key-env ANTHROPIC_API_KEY --allow-remote
```

For OpenAI Chat Completions, use the matching adapter, base URL, model and key:

```sh
python -m prompt_forge_harness run --provider openai-compatible --base-url https://api.openai.com/v1 --model YOUR_MODEL_ID --api-key-env OPENAI_API_KEY --allow-remote
```

Use the same options with `chat` for an interactive interview. Compatible servers can differ in supported models, context windows and parameters. [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) · [Gemini compatibility](https://ai.google.dev/gemini-api/docs/openai) · [Anthropic Messages](https://platform.claude.com/docs/en/api/messages)

## Sessions, decisions and recovery

- The default session lives in `.prompt-forge/session.sqlite3` under the working directory. Choose another path with `--session PATH` **before** the command. `start` refuses to overwrite an existing file. For another idea, select a new path.
- `status` shows whether a model or user reply is pending. `request` reproduces the pending turn, and `show` displays the last accepted model reply. `brief --out handoff.txt` exports the chronological conversation with user and assistant roles. Use `export` for the current standalone prompt.
- `request`, `brief`, and `export` accept `--out` with a new path to save UTF-8 text. Existing files, symlinks and the current session's SQLite sidecar paths are protected. Choose a new filename for each saved copy or omit `--out` to print to the terminal.
- The human chooses whether to keep, revise, test or drop the idea. Dropping it closes the session locally. A correction supersedes an unanswered turn and invalidates its ID. An export is available again once a new prompt incorporates the correction.
- If an import fails, check `status`. With a pending turn, use `request` to reprint it and ask the model to return the required format. After an accepted reply, use `show` or `export` to recover it. A provider error preserves the pending request. Reopening `chat` sends an awaiting model turn. If a process stopped during a call and the phase reads `sending`, check the provider first. Import a recovered matching reply or use `reply` to supersede it.
- For a device change, finish any running command, copy the session file, then pass its new path to `--session`. The database and text exports contain the conversation in plain text. Choose where to store or share them. A provider receives the full session context when you send a request to it.
- The harness checks reply structure, required review fields and turn identity. The model supplies the judgment. A specific counterexample and an observation that could reverse the recommendation are worth reading critically.

The workflow follows [Prompt Forge v0.6.0](https://github.com/HarryBurd33/prompt-forge/tree/v0.6.0) under the MIT license. See [tested behavior and remaining checks](docs/validation.md). Run the repository checks with `python -m unittest discover -s tests -v`.
