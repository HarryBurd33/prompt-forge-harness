# Run the open-weight check on a Lenovo

This walkthrough uses **Gemma 3 4B IT Q4_K_M** in **llama.cpp**. The harness's local API path has passed a loopback contract test. A real inference run with this harness and these weights is still outstanding. The laptop's OS, processor and available memory have not been verified. The examples below use Windows PowerShell.

## Downloads

- Install Python 3.10 or newer if `py --version` does not show a supported version. [Python for Windows](https://www.python.org/downloads/windows/)
- Download and extract this harness. Open a terminal in the folder containing `pyproject.toml`. [Harness source](https://github.com/HarryBurd33/prompt-forge-harness)
- Get a **llama.cpp** build for your Windows processor. A matching CPU build can run without a dedicated GPU. Extract the archive with its supporting files together. [Official releases](https://github.com/ggml-org/llama.cpp/releases)
- Download **`gemma-3-4b-it-Q4_K_M.gguf`**, approximately **2.49 GB**. Leave enough space for the runner and memory for the model and its context. This text-only check needs the GGUF model file. [Exact model file](https://huggingface.co/ggml-org/gemma-3-4b-it-GGUF/blob/main/gemma-3-4b-it-Q4_K_M.gguf) · [Gemma terms](https://ai.google.dev/gemma/terms)

## Start the server and the harness

In the extracted runner folder, replace the model path with the file you downloaded. Leave this terminal open. The server listens on the laptop's loopback address.

```powershell
.\llama-server.exe -m "C:\Models\gemma-3-4b-it-Q4_K_M.gguf" --alias gemma-3-4b-it --host 127.0.0.1 --port 9931 -c 8192
```

In a second terminal, open the harness repository. Use a fresh session filename for this test. An existing file resumes its conversation.

```powershell
py -m prompt_forge_harness --session lenovo.sqlite3 chat --provider openai-compatible --base-url http://127.0.0.1:9931/v1 --model gemma-3-4b-it --timeout 300
```

1. Enter `I want to build a searchable tool catalog because volunteers keep finding the cabinet locked. Help me decide whether to build it.` Check whether the answer distinguishes finding tools from getting access. It should give a credible objection, an alternative, and an observable reason to drop or reconsider the project.
2. Reply `We will try a staffed key handoff first. Have the receiving assistant prepare a one-page PDF for the coordinator.`
3. Reply `Actually, give the incoming shift lead an Excel workbook named Shift.xlsx instead. Draft now.` Check that the **prompt** asks a receiving assistant to create the workbook for the updated audience. It should drop the earlier PDF requirement and leave the workbook unbuilt.
4. Enter `/quit`. In a new terminal, in the same directory, run `py -m prompt_forge_harness --session lenovo.sqlite3 export --out prompt.txt`. Confirm the exported prompt retains the accepted trial, audience and filename.
5. Record the llama.cpp version, exact model file, whether the review and correction worked, and any repair needed. If the model produces invalid JSON, use `request --out request.txt` to recover the same turn. A model-generated text reply and a reply accepted by the harness are separate observations.

An existing, idle session can be copied to the Lenovo and reopened with `--session PATH`. Check `status` before sending another request. The manual chat route also works on the Lenovo without downloading model weights. [llama.cpp server options](https://github.com/ggml-org/llama.cpp/tree/master/tools/server)
