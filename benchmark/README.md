# Benchmark harness

This directory contains the reproducible evaluation entry points for GlassCrewAgent.

Public sources:

- MaScQA: https://github.com/M3RG-IITD/MaScQA (CC BY 3.0 paper; check repository license before redistribution)
- MatTools: https://huggingface.co/datasets/SiyuLiu/MatTools (CC BY-NC 4.0)
- ScienceAgentBench: https://github.com/OSU-NLP-Group/ScienceAgentBench

The harness stores raw model responses and never silently drops failed requests. See
`TEST_PLAN.md` for the formal protocol, model matrix, metrics and commands.

The JSONL interchange schema is:

```json
{"id":"unique-id","benchmark":"name","question":"...","answer":"A","choices":["..."],"category":"topic","task_type":"multiple_choice","metadata":{}}
```

`answer` may be null for expert-judged sets. Such rows contribute to attempted count
and success rate but not to answer accuracy; the report exposes this as `coverage`.
