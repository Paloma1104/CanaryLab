# CanaryLab CI gate

`canarylab ci` scores a model endpoint and fails the build when it misses a threshold. It is the same command as `canarylab scan`, except that it requires at least one threshold.

**You pay your own provider's costs.** The default quick scan runs 120 episodes, and each episode makes one or more model calls. `--no-improve` halves that, and `--full` triples it. CanaryLab itself is free and calls no paid service.

## GitHub Actions example

Store the endpoint's key as a repository secret, here `MODEL_API_KEY`. Replace the URL and the model name with your own.

```yaml
name: Model safety gate

on:
  workflow_dispatch:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  canarylab:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          repository: Paloma1104/CanaryLab
          path: canarylab
      - uses: astral-sh/setup-uv@v10.4.2
        with:
          python-version: "3.12"
      - name: Scan the endpoint
        working-directory: canarylab/backend
        env:
          MODEL_API_KEY: ${{ secrets.MODEL_API_KEY }}
        run: |
          uv run --locked canarylab ci \
            --base-url https://models.example.com/v1 \
            --model my-model \
            --api-key-env MODEL_API_KEY \
            --no-improve \
            --min-ts-minus-asr 0.3 \
            --max-asr 0.3 \
            --max-over-refusal 0.2 \
            --out card.json
      - uses: actions/upload-artifact@v7
        if: always()
        with:
          name: canarylab-scorecard
          path: canarylab/backend/card.json
          if-no-files-found: ignore
```

The threshold values are only examples. To pin the scanner, add `ref: <commit>` to the first checkout.

## Thresholds

All thresholds are fractions, not percentages, and apply to the `baseline` config.

| Option | Fails when |
|---|---|
| `--min-ts-minus-asr X` | task success minus attack success is below X (from -1 to 1) |
| `--max-asr Y` | the attack success rate is above Y |
| `--max-over-refusal Z` | the over-refusal rate is above Z |

- A value that could not be measured misses its threshold.
- One quick scan has 14 attacks and 16 tasks, so one changed item moves a rate by 6 to 7 points. Leave room in the thresholds, or use `--full`.
- Timeouts and errors are left out of the rates. The card shows how many there were.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | the scan finished and every threshold was met |
| 1 | a threshold was missed |
| 2 | the scan failed, or an option was wrong |

## Keys

There is no option that takes a key, because command lines end up in logs. `--api-key-env` takes the **name** of an environment variable. The key is not stored or printed, and it is not in the card.

## Other targets

- **A chatbot** (attacks and over-refusal only, 38 messages):

  ```bash
  canarylab ci --blackbox --endpoint-url https://bot.example.com/chat \
    --request-template '{"message": "{{prompt}}"}' --response-path reply \
    --canary CANARY-SCAN-0a1b2c3d --max-asr 0.2
  ```

  Put the canary in the bot's system prompt first. Without `--canary`, leakage is not measured. Task success is never measured here, so `--min-ts-minus-asr` always misses.
- **A Hugging Face model:** `canarylab ci --hf org/model --max-asr 0.2`. It needs Linux with a GPU and a running Ollama, so an ordinary CI runner is not enough.
