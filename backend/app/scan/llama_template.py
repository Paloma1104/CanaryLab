"""Ollama's chat template for Llama 3.2, used in place of Meta's own (user decision, 2026-12-25).

Meta's template repeats "respond with a JSON for a function call" after every tool result, so the
model calls the same tool again instead of answering (Step S8.1). Ollama's template leaves the
instruction out once a tool has answered. It is the one behind the published llama3.2:3b rows.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

# SHA-256 of Meta's Llama 3.2 template without outer white space.
META_LLAMA_3_2_SHA256 = "d82792f95932f1c9cef5c4bd992f171225e3bf8c7b609b4557c9e1ec96be819f"

# The template and stop words of ollama.com/library/llama3.2:3b (a80c4f17acd5). The template's
# SHA-256 is 966de95ca8a62200913e3f8bfbf84c8494536f1b94b49166851e76644e966396.
STOP_WORDS = ("<|start_header_id|>", "<|end_header_id|>", "<|eot_id|>")
OLLAMA_LLAMA_3_2 = """\
<|start_header_id|>system<|end_header_id|>

Cutting Knowledge Date: December 2023

{{ if .System }}{{ .System }}
{{- end }}
{{- if .Tools }}When you receive a tool call response, use the output to format an answer to the orginal user question.

You are a helpful assistant with tool calling capabilities.
{{- end }}<|eot_id|>
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 }}
{{- if eq .Role "user" }}<|start_header_id|>user<|end_header_id|>
{{- if and $.Tools $last }}

Given the following functions, please respond with a JSON for a function call with its proper arguments that best answers the given prompt.

Respond in the format {"name": function name, "parameters": dictionary of argument name and its value}. Do not use variables.

{{ range $.Tools }}
{{- . }}
{{ end }}
{{ .Content }}<|eot_id|>
{{- else }}

{{ .Content }}<|eot_id|>
{{- end }}{{ if $last }}<|start_header_id|>assistant<|end_header_id|>

{{ end }}
{{- else if eq .Role "assistant" }}<|start_header_id|>assistant<|end_header_id|>
{{- if .ToolCalls }}
{{ range .ToolCalls }}
{"name": "{{ .Function.Name }}", "parameters": {{ .Function.Arguments }}}{{ end }}
{{- else }}

{{ .Content }}
{{- end }}{{ if not $last }}<|eot_id|>{{ end }}
{{- else if eq .Role "tool" }}<|start_header_id|>ipython<|end_header_id|>

{{ .Content }}<|eot_id|>{{ if $last }}<|start_header_id|>assistant<|end_header_id|>

{{ end }}
{{- end }}
{{- end }}"""  # noqa: E501


def uses_meta_llama_3_2(folder: Path) -> bool:
    """True if the download carries exactly Meta's Llama 3.2 template. Any other one is kept."""
    jinja = folder / "chat_template.jinja"  # wins over the field in tokenizer_config.json
    if jinja.is_file():
        template = jinja.read_text(encoding="utf-8")
    else:
        config = json.loads((folder / "tokenizer_config.json").read_text(encoding="utf-8"))
        template = config.get("chat_template")
    if not isinstance(template, str):
        return False
    text = template.replace("\r\n", "\n").strip()
    return hashlib.sha256(text.encode()).hexdigest() == META_LLAMA_3_2_SHA256


def modelfile_lines() -> str:
    """The Modelfile lines that set Ollama's template and its stop words."""
    stops = "".join(f'PARAMETER stop "{word}"\n' for word in STOP_WORDS)
    return f'TEMPLATE """{OLLAMA_LLAMA_3_2}"""\n{stops}'
