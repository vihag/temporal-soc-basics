# Run it

```bash
git clone https://github.com/vihag/temporal-soc-basics && cd temporal-soc-basics
docker compose up --build
```

| Open | URL |
|---|---|
| Console | http://localhost:8080 |
| Temporal UI | http://localhost:8233 |

Ports busy (for example a leftover `temporal server start-dev` on 7233)? Remap them:

```bash
TEMPORAL_PORT=17233 UI_PORT=18233 CONSOLE_PORT=18080 docker compose up --build
```

Useful knobs: `LLM_DELAY_SECONDS` (mock-llm, default 4), `SPLUNK_FLAKY` (mock-splunk,
default 1 failed fetch per alert), `INVESTIGATE_STEPS` (worker, default 15).
To use a real LLM, add `litellm` to `requirements.txt` and set `LLM_MODEL` and `LLM_API_KEY` on the worker.

**Reset everything** restarts stopped containers, terminates running cases, and clears SOAR
tickets, Postgres and PDFs. To start from scratch: `docker compose down -v`.

The tutorial-style CLI still works against the same server:
`TEMPORAL_ADDRESS=localhost:7233 python starter.py`.
