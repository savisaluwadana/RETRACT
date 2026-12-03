# Optional live LLM integration

The model is a proposal selector, not an authority. It receives only action IDs,
decision labels, current statuses, an optional integer amount and the operator's
objective. It returns a single structured action_id. The trusted catalog owns
all payloads. Both the model adapter and existing revision-bound gateway reject
unknown or invalid selections; provider failure, refusal and malformed output
fail closed without falling back to a scripted answer.

## Reproduce without a model

```sh
python -m retract.llm_demo --db model-demo.rl --proof model-proof.json --trace model-trace.json
python -m retract.proof model-proof.json --db model-demo.rl
python -m retract.history --db model-demo.rl verify
```

## Use an actual local or hosted model

Install Ollama separately, start its local service and pull a compatible
structured-output model of your choice. Then run (replace MODEL with its name):

```sh
python -m retract.llm_demo --provider ollama --model MODEL --db local-model.rl --trace local-trace.json
```

Alternatively set OPENAI_API_KEY in your local environment (never commit it) and
provide a Responses API model that supports strict structured outputs:

```sh
python -m retract.llm_demo --provider openai --model MODEL --db hosted-model.rl --trace hosted-trace.json
```

The hosted call uses store=false, no tools, a fixed HTTPS endpoint and a bounded
output budget. This does not promise zero provider retention. Use only synthetic
or approved data; the selected provider receives the minimized catalog and
objective. Local Ollama uses loopback only; models are installed by the user.
Neither adapter downloads a model, creates an API key, or invokes external
financial operations. No redirects, ambient proxies or hidden retries.

The demo offers two valid simulated payment amounts and one unsupported option.
A risk correction occurs after the first proposal, so the old certificate is
blocked. A verified deterministic recovery restores the decision; a second
model selection can commit one simulated transfer under the native payment
policy. The report exposes observed revisions, chosen IDs, context digests and
outcomes. Provider selections are not assumed optimal; the graph recovery
solver remains independent of them.

Activity is exported in a separate diagnostic JSON trace, not in the authoritative
journal. It records selections (not authorization or commit) and sanitized error
categories, and is not authenticated. Native committed events remain authoritative.
The default CI run uses deterministic policy and injected provider response
fixtures; a successful live model call must be demonstrated separately.

Provider contracts:
- https://docs.ollama.com/api/chat
- https://platform.openai.com/docs/api-reference/responses/create

## Gemini 3.8 Flash

Get a key at https://aistudio.google.com/apikey and set GEMINI_API_KEY in your
local environment (GOOGLE_API_KEY is also supported). The model ID defaults to
gemini-3.8-flash. Run:

```sh
python -m retract.llm_demo --provider gemini --db gemini-live.rl --proof gemini-proof.json --trace gemini-trace.json
```

For Mission Control, restart retract-studio from the same configured terminal.
The top runtime panel reports whether a key is configured, not whether Google
has authenticated it. Click Run Gemini challenge to explicitly make two calls.
Optional RETRACT_GEMINI_MODEL changes the server-side model ID; no API key is
stored or returned to the browser. This live run uses a separate native
database, synthetic context and the same deterministic recovery gates. Errors,
including quota and availability failures, are shown without fallback.
The model's selection is not guaranteed to minimize payment size.

Provider reference: https://ai.google.dev/gemini-api/docs/structured-output
and https://ai.google.dev/gemini-api/docs/models.

### Local .env configuration (recommended)

Copy .env.example to .env in the repository root, fill in GEMINI_API_KEY,
then start retract-studio or the llm_demo CLI from that directory. Both entry
points read only the current directory's .env file at startup. Existing shell
environment variables take precedence per key; an explicit --model overrides
RETRACT_GEMINI_MODEL in the CLI. Library consumers may call
retract.config.load_local_env() explicitly. The loader accepts literal key=value
assignments (optional matching quotes), ignores unknown keys, and does not execute
shell syntax, expand variables or search parent folders. Use full-line comments.
The file is gitignored, but it is plaintext: restrict its permissions, never
share it or commit it, and rotate any exposed key. Restart to pick up edits.

The custom RETRACT Recovery Agent uses either the deterministic selector or
Gemini's structured action-ID selector. Neither is a general-purpose external
agent framework. The graph engine and native execution gates remain authoritative.
