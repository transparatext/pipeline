---
id: json_mode
version: v1
date: 2026-12-08
stage: any — appended by pipeline/llm.call to a run's system prompt when the provider refuses the run's JSON schema
  (Anthropic, 2026-12-07: "The compiled grammar is too large") and the call falls back to plain JSON mode
input: {schema} = the run's JSON schema, inserted by the caller
output: one JSON object; pipeline code checks it (a code left out is recorded as `missing`)
---
Answer with one JSON object and nothing else: no text before or after it, no code fences. The object must follow
this JSON schema exactly: every property it lists, in the order listed, nothing extra, and wherever the schema gives
a list of allowed values (`enum`), one of those values spelled exactly as given.

{schema}
