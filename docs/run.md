# Run it

!!! success "No keys or accounts needed"
    The Temporal dev server runs inside docker compose, and Splunk, the LLM, SOAR and Postgres are
    all local containers. You need Docker and nothing else.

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

Coming from an older version of this repo? Start clean: `docker compose down -v` first.

Useful knobs: `LLM_DELAY_SECONDS` (mock-llm, default 4), `SPLUNK_FLAKY` (mock-splunk,
default 1 failed fetch per alert), `INVESTIGATE_STEPS` (worker, default 15).

**Reset everything** restarts stopped containers, terminates running cases, and clears SOAR
tickets and containment, Postgres and PDFs.

The tutorial-style CLI works against the same server: `TEMPORAL_ADDRESS=localhost:7233 python starter.py`.
If you run your own `temporal server start-dev` instead of compose, register the search
attributes: `--search-attribute CaseStatus=Keyword --search-attribute Severity=Keyword`.

<small>Optional: to use a real LLM instead of the mock, add `litellm` to `requirements.txt` and set
`LLM_MODEL` and `LLM_API_KEY` on the worker. Not needed for the demo.</small>
