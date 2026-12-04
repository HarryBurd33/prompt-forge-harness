# Validation for v0.1.0

The release exercises two questions separately. Did a real model challenge the proposed project and retain the user's corrections? Did the harness preserve and validate the same exchange across entry points?

| Entry point | Evidence | Result |
| --- | --- | --- |
| Manual exchange through two fresh Codex CLI sessions using existing ChatGPT account access | Real model replies. GPT-6.2 Sol at medium effort requested. | The first response credited a catalog's usefulness for finding moved tools, identified the locked cabinet as a different problem, and suggested testing access with a designated backup keyholder. It gave conditions to drop or reconsider the catalog and asked one question. |
| Fresh model session for finalization | Real model reply, imported and exported through the CLI. | The user chose a staffed key handoff. The receiving model kept that choice, replaced the PDF for a coordinator with `Shift.xlsx` for the incoming shift lead, retained the weekly output destination and checks, and returned one prompt. A fresh CLI process exported the accepted text exactly. Both model turns completed on the first attempt. |
| OpenAI-compatible and Anthropic adapters | Local HTTP servers implementing the documented request/response contracts. | The complete start → review → correction → finalize → export sequence passed. Transport, message contents and chronological roles were checked. No paid provider calls were made. |
| Ollama | Loopback HTTP contract test | Verified `/api/chat`, the chosen model, non-streamed messages and reading the reply. Live generation with open weights is deferred to the Lenovo. |
| Manual transfer and recovery | Separate CLI processes, captured synthetic responses and a copied idle SQLite session | A stale reply, a duplicate reply and the wrong reply type were rejected. The correct reply could still be imported. The copied session resumed its pending turn on a new path. |
| Other chat products and API deployments | Manual protocol or documented adapter compatibility | Product-specific verification remains paused. The Gemini route uses Google's documented OpenAI-compatible prefix. |

Run `python -m unittest discover -s tests -v` from the project root. Network tests bind only to a disposable loopback server. The tests cover the reply schema, session state, cancellation, immediate drafting, provider failures, retries and CLI export. The [Lenovo test](lenovo.md) gives the steps and acceptance criteria for the remaining open-weight run.

The model's judgment still needs a reader. Accepting a structured review verifies that the fields are present and associated with the pending turn. It cannot prove that a counterargument is persuasive, that two questions are semantically independent, or that a model has used the evidence fairly. Raw session files and account details are private and are excluded from this repository.
