# API

`orbit serve` listens on `http://127.0.0.1:8377`. Every request needs the header
`Authorization: Bearer <owner key>`. A key is never accepted in an address.

| Request | What it does |
| --- | --- |
| `POST /jobs` with `{"request": "..."}` | Start a job |
| `GET /jobs` | List jobs, without their tasks and findings |
| `GET /jobs/{id}` | One job with its tasks and findings |
| `POST /jobs/{id}/answer` with `{"answer": "...", "task_id": "..."}` | Answer a question. `task_id` is only needed when several are open |
| `POST /jobs/{id}/approve`, `/reject`, `/stop` | `changed` is false if there was nothing to do |
| `GET /settings`, `PUT /settings/{who}` | Read and change each role's count, model, effort and tries |
| `GET /options`, `PUT /options` | Use the whole team always, and the daily limit |
| `GET /models` | Models, and whether each can be used |
| `GET /memory/search?q=`, `GET /memory/{kind}` | Search and list memory |
| `PUT` or `DELETE /memory/{kind}/{id}` | Correct or forget a memory |
| `GET /events` | The event stream. Send `Last-Event-ID` to continue from there |

## Job states

| State | May move to |
| --- | --- |
| queued | planning, failed, stopped |
| planning | working, checking, question, failed, stopped |
| working | checking, question, failed, stopped |
| checking | working, question, waiting_for_you, done, failed, stopped |
| question | planning, working, checking, failed, stopped |
| waiting_for_you | done, stopped |
| done, failed, stopped | nothing |

After a restart, unfinished jobs are marked stopped with "Orbit restarted". A job that is
`waiting_for_you` is kept, because it needs no helpers, only your decision.

## Commands

    uv run orbit serve                                      # start Orbit
    uv run orbit serve --local-memory                       # for tests: forgets on exit, and says so
    uv run orbit ask "..."                                  # send a job and watch it
    uv run orbit connectors                                 # which connectors work
    uv run orbit settings                                   # the team
    uv run orbit settings builder --count 3 --effort high   # 1 to 6, the same for scout and breaker
    uv run orbit settings --always-all on --daily-usd 5
    uv run python scripts/deploy.py                         # deploy the last commit
    uv run python scripts/deploy.py key                     # copy the owner key
    uv run python scripts/deploy.py replay JOB_ID           # keep a finished live job as the replay
