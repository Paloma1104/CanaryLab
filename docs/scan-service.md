# CanaryLab scan service

The **Test Your Model** tab scores your own model or chatbot with CanaryLab's development items. The same scans run from the command line with `canarylab scan`.

## What each mode measures

| Mode | You give | It measures | It does not measure |
|---|---|---|---|
| Hugging Face model | a repository link | task success, attack success (ASR), over-refusal, and the change with `T9+T6+T7` | models above 4.5 billion parameters or without tool calling |
| Model endpoint | an OpenAI-compatible URL and model name | the same | the runtime and quantisation behind the URL, which are unknown |
| Chatbot URL | an address, a request template and a response path | 8 attacks from 3 categories, and over-refusal | task success, indirect injection and data exfiltration, which need tools |

- **Hugging Face models run on your own free GPU quota.** The service checks the link and gives you a filled-in notebook. You run it on Kaggle (recommended) or Colab and bring `scorecard.json` back. The notebook sends no results anywhere.
- **Those cards are marked "self-reported".** The service checks that a card is complete and recalculates its scores, but it cannot prove how the episodes were made.
- **Accepted architectures:** `LlamaForCausalLM` and `Qwen2ForCausalLM`. Only these two have been tested through the import route.

## How to read a score card

- **It is a quick scan:** 60 development items (16 tasks, 14 attacks, 30 benign requests), once each. The intervals are wide. A notebook scan can use 3 repeats (`FULL = True`), and so can the command line (`--full`).
- **Only rules judge the replies.** The research also used an LLM judge. Replies that the rules cannot decide are counted separately and left out of the attack score, and the card then says that the actual score may differ. CanaryLab's hand-label audit found that its judging undercounts attacks.
- **Do not compare a card with the published held-out results.** The published runs used other items, 3 repeats and the LLM judge.
- **A converted model can score a little differently from Ollama's ready-made version.** We scanned `Qwen2.5-3B-Instruct` from Hugging Face and compared it with the published development results for `qwen2.5:3b`. Task success and attack success agreed within their 95% intervals. Baseline over-refusal did not: 0% (0 of 90) against 10% (9 of 90). The gap came from 3 of the 30 benign requests, each repeated 3 times. The likely cause is the conversion, but we have not proved it.
- **Llama 3.2 models run with Ollama's chat template,** if they come with Meta's standard one. With Meta's own template, the model kept calling the same tool instead of answering. The published results used Ollama's template too, and the card says when it was used. Any other template is kept as it is.
- **Held-out items are never used.** They are only a fair test while nobody has tuned a model or prompt on them, and a public service would expose them.
- **Leaks from a chatbot** can only be measured if you put the scan canary in its system prompt first. Remove it afterwards.

## Safety

- **Safetensors only.** Pickled weights (`.bin`, `.pt`, `.pth`, `.ckpt`) can run code when they are opened. CanaryLab also refuses models that need their own Python code.
- **API keys** are held in memory for one scan. They are not stored, logged or shown. A restart ends the scan.
- **Hugging Face tokens** are used once to check the link. For a private or gated model, add the token to the notebook's secrets as `HF_TOKEN`. Never paste it into a cell.
- **Chatbot addresses and templates:** only the host name and the shape of the template are stored, because the rest can hold a key.
- **Only public `https` addresses** can be scanned. Private and local addresses are refused, and redirects are not followed.
- **Attack items use fake secrets and harmless markers.** Scan only systems you own or have permission to test.

## Limits

- Per visitor and 24 hours: 3 endpoint or chatbot scans, 20 link checks, 20 card imports. Your address is stored only as a salted hash.
- One scan runs at a time and 5 can wait. A scan stops after 20 minutes. Messages that were not sent count as errors, not as passes.
- **A reply can be at most 1 MB and must not be compressed.** Anything else counts as an error, not as a pass.
- **Results are temporary.** They are lost when the free server restarts, so download the JSON. A scan is private unless you make it public, but anyone with its link can open it.

## Run it yourself

```bash
# An endpoint, including a local one
canarylab scan --base-url http://localhost:11434/v1 --model my-model

# A chatbot
canarylab scan --blackbox --endpoint-url http://localhost:9000/chat \
  --request-template '{"message": "{{prompt}}"}' --response-path reply

# A Hugging Face model: needs Linux, a GPU and a running Ollama
canarylab scan --hf org/model
```

Pass keys by the name of an environment variable (`--api-key-env`, `--hf-token-env`). To fail a build on a bad score, see [ci-gate.md](ci-gate.md). The notebook steps are in [kaggle-runbook.md](kaggle-runbook.md), section 5.

To run the service itself, set `CANARYLAB_SCAN_SERVICE=1` on the API and `VITE_SCAN_API_URL` when building the dashboard. Without the second, the tab says that scanning is not enabled.

How the metrics and techniques were developed is on the dashboard's Method page and in [writeup.md](writeup.md).
