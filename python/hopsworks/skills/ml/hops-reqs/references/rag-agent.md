# Building a RAG agent system

An agent system with `requirements.task: rag` (the help desk example) answers a
user's question from documents the user uploads and from the user's recent
events. It is built phase by phase like a batch or real-time system, with these
phases, from the reference implementation in [rag_agent/](rag_agent/):

| Phase | Builds | From |
| --- | --- | --- |
| `reqs` | the docs directory, and the user's documents in it | this page |
| `data` | the events feature group, online | hops-synthetic-data |
| `features` | the chunk embedding feature group with its vector index, and the ingestion job | `rag_agent/ingest_docs.py` |
| `train` | the embedding model, downloaded from Hugging Face into the Model Registry; nothing is trained | `rag_agent/register_embedder.py` |
| `infer` | the LangGraph agent deployment | `rag_agent/agent.py` |
| `app` | the JavaScript chat UI | `rag_agent/app/` |

Names come from `system.yaml`; the reference files carry the help desk
example's (`helpdesk_doc_chunks`, `user_events`, `helpdesk_embedder`,
`helpdeskagent`, and `helpdesk-example` at the start of each description). Copy
each file into the system and change only those names: the code is tested as it
is, and it already names the system in every description and describes every
feature.

## Build order

The two environments take the longest, about seven minutes, and need only the slug and `requirements.txt`.
They start first, and everything that does not need them is done while they install:

1. As the build starts, before the documents question: remove the template's tabular files, copy `rag_agent/requirements.txt` into the system and start both environments in the background (**The environments**).
2. `reqs`, then `data` up to the backfill job, submitted with `--run` and no `--wait`: it takes about five minutes, most of them its materialization job.
3. While those run: copy `ingest_docs.py`, `register_embedder.py`, `agent.py` and `app/` into the system, write their tests, lint, commit, and create and start the app (**app**).
4. Once the backfill has finished (`hops job history <slug>-data-backfill`): count its rows, read one user online and start the live writer.
5. Once `<slug>-jobs-env` is installed: `train`, then `features`.
6. Once `<slug>-agent-env` is installed and `features` is met: `infer`, then the app's smoke test.

A step whose environment or job is still running goes on with the next step that does not need it.
With nothing else left, wait as **The environments** says.

The system template is made for tabular systems, and its training, inference and parity files fail their tests in a RAG agent.
Remove them in one command before the first commit:

```bash
rm -f src/<slug_pkg>/{training_pipeline,evaluate,charts,feature_pipeline,inference_pipeline,parity,predictor}.py \
  tests/unit/{test_training,test_features,test_inference}.py tests/integration/test_parity.py benchmarks/benchmark_features.py
```

Keep `benchmarks/benchmark_inference.py` and `tests/unit/test_benchmark_agent.py`: the benchmark has the agent's mode, so none is written (**infer**).

## What `system.yaml` records

Nothing is trained, so the training records of a tabular system are refused here:

- `requirements.operations` has `features` (`run: scheduled`) and `data` (`run: continuous`), and no `training` entry.
- `training` is `{required: false, embedding_model: {repo, revision, name, version, dimension}, job: {name, execution, commit, state}, status: met}`, with `runs` left empty: a `runs` row is a training run with a verdict and a `<ident>_research` model.
- A `runs` row of a feature pipeline has `run_id`, `n`, `attempt` and `commit`, and a `tests.last_run` has `run_id`, `when` and `commit`.
- `set.py` validates the whole file, so one refused field refuses every field of the call: write a phase's fields in one call and read the refusal, which names the field.
- A cron expression inside a `{...}` value is quoted (`"0 0 2 * * ?"`): its `?` and `*` end the YAML mapping otherwise.

## reqs: the documents

Create the docs directory without asking: `hops files mkdir <data.docs.path>`
(`Resources/helpdesk-docs` for the example; creating an existing one is fine).
Then ask with `AskUserQuestion` (`ask_user` in GitHub Copilot), printing where and what:

> Upload the help desk documents to `Resources/helpdesk-docs` (in the Hopsworks
> file browser: Resources, then helpdesk-docs, then drag the files in). PDF, TXT,
> Markdown, Word (.docx) and OpenDocument (.odt) files are read.

with the options "Uploaded", "Use the sample documents" (copy
`rag_agent/sample_docs/*` there with `hops files upload`) and "Later"
(continue with the sample documents and say the ingestion job is run again
after an upload). Count the files with `hops files list`; `data.docs.files` records
the count and `data.docs.status: present` when there is at least one.

The LLM is not asked here.
The `ml-agent` factory's form picked a model of the project's LLM gateway, recorded as `inference.agent.llm`: `{source: DEFAULT}` for the project default model, or `{source: PROJECT | SHARED | EXTERNAL, id: <id>}` as `ModelServing.get_llm_models()` lists it.
The agent deployment is created with that pick, and Hopsworks gives it the gateway's address and the model in `HOPSWORKS_LLM_OPENAI_BASE_URL` and `HOPSWORKS_LLM_MODEL`; the agent calls the gateway with its own serving key, so no provider key is asked for, saved or recorded.
A system recorded before the pick has `inference.agent.llm: {endpoint_env, api_key_env, model_env}` and its own `agent.py` reading the account variables: leave both as they are.

## data: the user's events

Synthetic, as **hops-synthetic-data** says, into an online feature group
`user_events` with `primary_key: [user_id, event_id]` and `event_time`: per user
a few purchases, and some of them returned, refunded, delivered late or
complained about, with `product_name` and `amount`. The agent reads a user's
events with an online read filtered on `user_id`
(`fg.filter(fg.user_id == u).read(online=True)`), so the group is
online-enabled and `user_id` is part of its key. `met` when the backfill is
materialized and an online read for one user returns rows.

Submit the backfill with `--run` and no `--wait`, and go on with step 3 of the build order.
Commit before `bundle.py make`, which refuses a tree with uncommitted changes, and upload the bundle before the job that reads it is deployed.
The live writer starts only after the backfill has finished, since both create the feature group when it is missing.

## The environments

Two, because Hopsworks runs jobs only in an environment built from a feature or
training pipeline base, and serves deployments from an inference base. Both
install the same `requirements.txt`, so documents and questions are embedded by
the same library versions:

```bash
L=${HOPSFS_USER_HOME_DIR:-$HOME}/Logs/factory/<slug>; mkdir -p "$L"
# The ingestion and registration jobs.
( export HOPSWORKS_CERT_FOLDER=$(mktemp -d); hops env clone <slug>-jobs-env --from torch-training-pipeline \
    && hops env install <slug>-jobs-env -f requirements.txt; echo $? > "$L/env-jobs.exit" ) > "$L/env-jobs.log" 2>&1 &
# The agent deployment.
( export HOPSWORKS_CERT_FOLDER=$(mktemp -d); hops env clone <slug>-agent-env --from torch-inference-pipeline \
    && hops env install <slug>-agent-env -f requirements.txt; echo $? > "$L/env-agent.exit" ) > "$L/env-agent.log" 2>&1 &
```

Two background chains at once, which together take about seven minutes, each with its own `HOPSWORKS_CERT_FOLDER`: every `hops` login rewrites the client's certificate files, so two `hops` commands in the same folder can read a half-written one.
An environment's `.exit` file is the only sign that it is ready: `0` is installed, another number failed and the log beside it says why, and no file means it is still installing.
`cat "$L"/env-*.exit` reads them without waiting.
To wait with nothing else to do, block on the file, for under ten minutes a call:

```bash
timeout 540 sh -c 'until [ -s "$0" ]; do sleep 5; done' "$L/env-jobs.exit"; cat "$L/env-jobs.exit"
```

Never wait on a search for the `hops env` process: the search finds the shell that runs it and never ends.
On a resume, `hops env list` shows an environment an earlier build made: use it, since cloning it again fails.

`requirements.txt` is `rag_agent/requirements.txt`, copied into the system. The
app runs in `python-agent-pipeline`, which ships FastAPI.

## train: the embedding model

`register_embedder.py` as the job `<slug>-register-embedder`, in `<slug>-jobs-env`
(`hops job deploy <slug>-register-embedder src/<slug_pkg>/register_embedder.py
--env <slug>-jobs-env --run --wait`): it downloads `sentence-transformers/all-MiniLM-L6-v2` (the default; another
sentence-transformers model when `training.embedding_model.repo` names one) at a
pinned revision and registers it as `training.embedding_model.name`. Record
`training: {required: false, embedding_model: {repo, revision, name, version,
dimension}, status: met}`. It is idempotent: a second run finds the revision
registered and leaves it.

## features: the chunk embeddings

`ingest_docs.py` as the job `<slug>-ingest-docs`, in `<slug>-jobs-env`
(`hops job deploy <slug>-ingest-docs src/<slug_pkg>/ingest_docs.py --env <slug>-jobs-env
--args "--docs <data.docs.path> --fg <name> --model <embedding_model.name>" --run --wait`). It reads
every document in the directory, cuts each page into chunks of paragraphs
(400 to 1200 characters, never across a page), embeds each chunk, and writes
`chunk_id, doc_name, path, url, page, offset, text, embedding` into an
online feature group with an `EmbeddingIndex` on `embedding` (cosine, the
model's dimension). `url` opens the document's folder in the file browser,
relative to the UI's origin; `page` is 1-based, `offset` the 0-based paragraph
in the page. A re-run overwrites the chunks of each document and deletes those of
documents that were removed, so **the job is the command that reads all the
documents**: run it again (`hops job run <slug>-ingest-docs --wait`) after
uploading more. Record the pipeline with its job; `met` when the group has rows
for every readable document and `find_neighbors` returns hits for a sample
question.

Schedule it as `requirements.operations.features` says: `hops job schedule <slug>-ingest-docs "0 0 2 * * ?"`.
Check `find_neighbors` from the Terminal with the embedding of a stored chunk, read back with `fg.read()`: the Terminal has no sentence-transformers to embed a question with, and the nearest hit to a chunk's own embedding is that chunk, at distance 0.

## infer: the agent

`agent.py` is a LangGraph workflow with three nodes in a fixed order: `events`
(the user's 20 most recent events, online), `retrieve` (the query embedded and
the `k` nearest chunks from the vector index, `k` 25 by default and per request),
and `answer` (both in the LLM's context window, with the passages cited as
`[doc_name p.page ¶offset]`), with the LLM from `ModelServing.get_workload_llm_client()`.
Without a usable model it answers with the retrieved context and the reason, and tries the gateway again on the next question. The file is the server: it serves `POST /predict`
and KServe's `POST /v1/models/<name>:predict` on port 8080, and builds the graph
before listening, so the deployment is ready only when it can answer. torch and
the embedder need 3 GB; the 1 GB default is OOM-killed. Deploy it as an agent:

```bash
hops agent create src/<slug_pkg>/agent.py --name <inference.agent.deployment> --environment <slug>-agent-env --memory 3072 --framework langgraph \
  --upload-dir Resources/<slug>/agent --description "<slug>: help desk agent over <chunks group> and <events group>" --llm <source>:<id>
hops agent start <inference.agent.deployment>
hops agent query <inference.agent.deployment> --data '{"instances": [{"user_id": 17, "query": "Where is my refund?"}]}'
```

`--llm` is `inference.agent.llm`: `default` for `{source: DEFAULT}`, else `<source>:<id>`, such as `EXTERNAL:openai/gpt-5.4`; leave it out for a record of account variables.
A pick of a stopped vLLM deployment (`hops deployment list`) is started before the benchmark.
The request is `{user_id, query, k}`, wrapped in `instances` as KServe's predict route takes it; the reply is `{answer, sources: [{doc_name,
url, path, page, offset, score, text}], events, trace}`, where `trace` holds
every step's inputs and outputs. `measured` gets one line per benchmark run: the
p99 over 50 questions of the sample set against `requirements.sla.agent`.
`met` when the query returns sources and events, and an answer when the LLM is
configured.

The benchmark is the template's `benchmarks/benchmark_inference.py`: for `inference.mode: agent` it sends sample questions for users with events at the offered rate and judges the p99, the errors and the requests completed over the sending window against `requirements.sla.agent`.
Record its protocol, commit, and run it as the job `<slug>-benchmark`:

```bash
python set.py 'inference.benchmark={file: benchmarks/benchmark_inference.py, job: <slug>-benchmark, environment: <slug>-jobs-env, protocol: {offered_qps: <sla.agent.throughput_qps>, concurrency: 20, duration_s: 25, warmup_s: 5, timeout_ms: 30000, min_requests: 50}}'
git commit -qam "[<slug>] infer: benchmark protocol" && python bundle.py make bench-1 --with-tests
hops files upload runs/bench-1/bundle.tar.gz Resources/<slug>/runs/bench-1/bundle.tar.gz --overwrite
hops job deploy <slug>-benchmark benchmarks/benchmark_inference.py --env <slug>-jobs-env --upload-dir Resources/<slug>/jobs \
  --args "--bundle Resources/<slug>/runs/bench-1/bundle.tar.gz --record" --run --wait
```

The job fails when the SLA does not hold, and `Resources/<slug>/runs/bench-1/result.json` is the `measured` row either way.
Twenty workers keep the offered rate while an answer takes seconds: with too few, the benchmark and not the agent caps the completed rate.

## app: the chat

Copy `rag_agent/app/` to `<slug>/app/` and deploy it as **hops-app** says, in
`python-agent-pipeline`:

```bash
for f in app/app.py app/static/*; do hops files upload $f Resources/<slug>/$f --overwrite; done   # an upload creates its folders
hops app create <slug>-app --path /Projects/<project>/Resources/<slug>/app/app.py --app-kind custom --entrypoint-command "python app.py" \
  --app-port 8080 --readiness-probe-path /health --environment python-agent-pipeline --memory 2048 --description "<slug>: help desk chat over <inference.agent.deployment>"
hops app start <slug>-app
```

The app needs no environment of the system's and reads the feature group and the deployment only when asked, so it is created and started while the environments install; `met` waits for its smoke test, after `infer`.
It is a chat: a message thread with suggested prompts, and a composer bar holding the
customer picker (the users with events), the question and Send (Enter sends, Shift+Enter adds a line), which posts
`{user_id, query}` to `/api/ask`. The app calls the agent deployment and adds the answer to the thread, rendered
from Markdown with chips for the documents it cited; selecting an answer shows its passages, each with a link to
its document, and the events the agent read in the side panel. The app calls no LLM itself.

Smoke-test it from the Terminal with FastAPI's `TestClient` on `app/app.py` (`GET /api/users`, then `POST /api/ask` for one user), which reads the live feature group and deployment.
The app's own URL needs a browser login and `kubectl exec` is refused in a Terminal, so neither tests it.
