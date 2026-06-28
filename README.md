# Provenance Guard

Provenance Guard is a small Flask backend for **text provenance detection** — it tries to estimate whether a piece of submitted text was likely written by an AI, likely written by a human, or whether it honestly can't tell.

It is built to be careful and transparent rather than confident. The whole point is to give a *risk signal*, not a verdict, and to give creators a way to push back when they think the system got it wrong.

## 1. Project Overview

What it does:

- Accepts submitted text along with a `creator_id`.
- Returns an attribution: `likely_ai`, `likely_human`, or `uncertain`.
- Returns a confidence score and a plain-English transparency label.
- Lets creators appeal a classification they disagree with.
- Rate-limits submissions so the service isn't easy to spam.
- Writes a structured audit trail to `audit_log.json`.

The design bias is intentional: when the signals disagree, the system leans toward `uncertain` instead of accusing a human of using AI. Wrongly flagging real human writing is the expensive mistake here, so the logic is built to avoid it.

## 2. Architecture

The app is one Flask service with a few clearly separated responsibilities:

- **Flask API layer** — handles routing, request validation, and JSON responses.
- **Groq LLM signal** — asks a Groq-hosted model to classify the text.
- **Stylometric heuristics signal** — measures surface-level writing features locally.
- **Weighted confidence combiner** — merges the two signals into one attribution + confidence.
- **Transparency label generator** — turns the result into a human-readable explanation.
- **Appeal endpoint** — records creator disagreement for later review.
- **JSON audit log** — appends a structured record for every submission and appeal.

Request flow for a submission:

```
POST /submit
   → validate input (text, creator_id)
   → Groq LLM signal  ─┐
   → stylometry signal ─┤→ weighted combiner → attribution + confidence
                        ┘            → transparency label
   → write audit log entry
   → return JSON response
```

Key files:

- `app.py` — routes, signal orchestration, scoring, and logging.
- `stylometry.py` — stylometric feature helpers.
- `audit_log.json` — the on-disk JSON audit trail.

## 3. How to Run Locally

Prerequisites: Python 3.10+ and `pip`.

1. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

2. Create a `.env` file with your Groq key (and optionally a port):

   ```
   GROQ_API_KEY=your_key_here
   PORT=5050
   ```

3. Start the server:

   ```bash
   python app.py
   ```

   It runs on `http://0.0.0.0:5050` by default.

4. Confirm it's alive:

   ```bash
   curl http://localhost:5050/health
   # {"status": "ok"}
   ```

> If `GROQ_API_KEY` is missing, the Groq signal gracefully falls back to an `uncertain` result instead of crashing — useful for testing the rest of the pipeline offline.

## 4. API Endpoints

| Method | Path      | Purpose                                  |
|--------|-----------|------------------------------------------|
| GET    | `/health` | Liveness check.                          |
| POST   | `/submit` | Classify submitted text.                 |
| POST   | `/appeal` | Appeal a previous classification.        |
| GET    | `/log`    | Return the most recent audit entries.    |

### POST /submit

Request:

```json
{
  "text": "The text you want classified.",
  "creator_id": "creator-123",
  "title": "optional title"
}
```

Response:

```json
{
  "content_id": "generated-uuid",
  "creator_id": "creator-123",
  "title": "optional title",
  "attribution": "likely_human",
  "confidence": 0.8,
  "label": "This content was flagged as likely human-written...",
  "signals": { "groq_llm": { ... }, "stylometric_heuristics": { ... } },
  "status": "classified"
}
```

Returns `400` if `text` or `creator_id` is missing or empty.

### POST /appeal

Request:

```json
{
  "content_id": "generated-uuid",
  "creator_reasoning": "Why I think the classification is wrong."
}
```

Returns `400` for missing fields and `404` if no matching submission exists.

### GET /log

Returns the last 10 audit log entries as `{"entries": [...]}`.

## 5. Detection Signals

The system combines two independent signals.

### Groq LLM classifier

- Sends the text to a Groq-hosted model and asks it to classify provenance.
- Returns a `label` (`likely_ai` / `likely_human` / `uncertain`), a `score` between 0 and 1, and a short `reason`.
- If Groq is unavailable or errors out, it returns a neutral `uncertain` / `0.5` result so the pipeline keeps working.

### Stylometric heuristics

A local, no-API signal that looks at surface-level structure of the writing:

- Sentence count
- Word count
- Average sentence length
- Sentence length variance
- Type-token ratio (vocabulary variety)
- Punctuation density
- Repeated word ratio

These features are turned into an internal AI-likeness score, which becomes a `label`, a `score`, and a `reason`. Stylometry is deliberately treated as a *supporting* signal, not an authority (see scoring below).

## 6. Confidence Scoring

The two signals are combined with fixed weights:

- **Groq weight: 0.65**
- **Stylometry weight: 0.35**

Each signal contributes a probability toward AI and toward human, and those are weighted and summed into a `weighted_ai_score` and a `weighted_human_score`.

Basic decision rules:

- `weighted_ai_score >= 0.75` → `likely_ai`
- `weighted_human_score >= 0.75` → `likely_human`
- otherwise → `uncertain`

### False-positive protection

On top of the basic thresholds, there are guardrails to stop the system from wrongly accusing human writing:

- If **Groq says `likely_ai` but stylometry says `likely_human`**, the result is `uncertain` — *unless* the Groq score is above **0.90**, in which case it trusts Groq.
- If **stylometry says `likely_ai` but Groq says `likely_human`**, the result is `uncertain`.

Why this matters: stylometry is shallow and easy to fool (formal, polished writing can look "AI-like"), so it is **not allowed to strongly accuse content of being AI-generated on its own**. The LLM signal carries more weight, and when the two genuinely disagree, the system backs off to `uncertain` rather than risk a false positive against a real person.

### Example outputs

**High-confidence human example**

```json
{
  "attribution": "likely_human",
  "confidence": 0.8,
  "llm_score": 0.85,
  "stylometry_score": 0.7,
  "weighted_ai_score": 0.203,
  "weighted_human_score": 0.797
}
```

Both signals agree the text is human, so the weighted human score clears 0.75 and we get a confident `likely_human`.

**Lower-confidence uncertain example**

```json
{
  "attribution": "uncertain",
  "confidence": 0.73,
  "llm_score": 0.85,
  "stylometry_score": 0.5,
  "weighted_ai_score": 0.728,
  "weighted_human_score": 0.273
}
```

The weighted AI score is high (0.728) but doesn't reach the 0.75 bar, and stylometry is on the fence (0.5), so the system stays honest and returns `uncertain`.

## 7. Transparency Labels

Every classification includes a plain-English label so the result is understandable without reading the scores. There are exactly three variants:

**likely_ai:**

> This content was flagged as likely AI-generated. Our system found strong AI-like patterns, but this result is not a guarantee. The creator may appeal this classification.

**likely_human:**

> This content was flagged as likely human-written. Our system found strong human-writing patterns, but this result is not a guarantee.

**uncertain:**

> The origin of this content is unclear. Our system found mixed signals, so this content should not be treated as definitely AI-generated or definitely human-written.

## 8. Appeals Workflow

Creators can challenge a classification through `POST /appeal`.

1. The request provides a `content_id` and `creator_reasoning`.
2. The system looks back through the audit log to find the original submission for that `content_id`.
3. It writes a new appeal entry that captures the `previous_attribution` and `previous_confidence` along with the creator's reasoning.
4. The appeal `status` is set to `under_review`.
5. **The system does not automatically reclassify the content.** An appeal is a flag for human review, not a re-run of the model.

This keeps a human in the loop for the decisions that matter most.

## 9. Rate Limiting

Rate limiting uses Flask-Limiter and is applied to **`POST /submit` only**:

- **10 requests per minute**
- **100 requests per day**

The reasoning: these limits are generous enough for normal testing and real creator use, but they stop someone from hammering the endpoint with rapid-fire spam (which also keeps Groq usage in check).

Example of what hitting the per-minute limit looks like (status codes from twelve quick submissions):

```
200
200
200
200
200
200
200
200
200
200
429
429
```

The first ten succeed; the eleventh and twelfth get `429 Too Many Requests`.

## 10. Audit Logging

All activity is written as structured JSON to `audit_log.json`. Entries are appended, and `GET /log` returns the most recent ones.

**Submission entries** include:

- `event_type` (`"submission"`)
- `timestamp`
- `content_id`
- `creator_id`
- `attribution`
- `confidence`
- `llm_score`
- `stylometry_score`
- `weighted_ai_score`
- `weighted_human_score`
- `signals_used`
- `label`
- `status` (`"classified"`)

**Appeal entries** include:

- `event_type` (`"appeal"`)
- `timestamp`
- `content_id`
- `creator_id`
- `appeal_reasoning`
- `previous_attribution`
- `previous_confidence`
- `status` (`"under_review"`)

## 11. Example Outputs

**Submission log entry:**

```json
{
  "event_type": "submission",
  "timestamp": "2026-06-27T12:00:00+00:00",
  "content_id": "generated-uuid",
  "creator_id": "creator-123",
  "attribution": "likely_human",
  "confidence": 0.8,
  "llm_score": 0.85,
  "stylometry_score": 0.7,
  "weighted_ai_score": 0.203,
  "weighted_human_score": 0.797,
  "signals_used": ["groq_llm", "stylometric_heuristics"],
  "label": "This content was flagged as likely human-written...",
  "status": "classified"
}
```

**Appeal log entry:**

```json
{
  "event_type": "appeal",
  "timestamp": "2026-06-27T12:05:00+00:00",
  "content_id": "generated-uuid",
  "creator_id": "creator-123",
  "appeal_reasoning": "I wrote this myself, it's just my formal writing style.",
  "previous_attribution": "likely_ai",
  "previous_confidence": 0.78,
  "status": "under_review"
}
```

## 12. Known Limitations

This system is a rough risk signal, and it's worth being upfront about where it struggles:

- **Polished or formal writing can be misread.** Writing that is very clean, formal, or written by a non-native English speaker may be wrongly treated as AI-like, because both the LLM and the stylometry signal can associate formal structure with AI writing. This is a real fairness risk.
- **Very short text is hard to classify.** Stylometry needs enough words to measure anything meaningful, so short submissions give it too little to work with and results get shaky.
- **It is not proof of authorship.** A result is a *risk signal*, not evidence. It should never be treated as proof that a specific person did or did not use AI.

## 13. Spec Reflection

Writing to a spec helped a lot. It forced clean separation between the pieces that are easy to tangle together: detection (the two signals), confidence scoring, transparency labeling, appeals, and audit logging each became their own concern instead of one giant function.

Where the implementation diverged from a naive reading of the spec: I added **conservative false-positive protection** and chose to return `uncertain` whenever the two signals genuinely disagree. The spec could have been satisfied with a simpler "highest score wins" approach, but accusing human creators of using AI is high-risk and hard to undo, so I deliberately built the logic to err toward caution.

## 14. AI Usage

In the spirit of the project, here's an honest account of how I used AI while building it:

1. **Transparency label function** — I used AI to help draft the initial label text, then revised it so the labels depend on the *final* attribution and confidence rather than being hardcoded or guessed.
2. **Appeal endpoint** — I used AI to help build `POST /appeal`, then verified it manually with `curl` and by inspecting the resulting `audit_log.json` entries to confirm the appeal was recorded correctly.
3. **Audit log review** — I used AI to review the audit log entries for completeness, which caught a missing `event_type` field on submission entries that I then fixed.

In every case I reviewed and tested the output myself rather than taking it as-is.

## 15. Portfolio Walkthrough Notes

Things worth highlighting when demoing this project:

- **Two independent signals combined with weights**, not a single black-box call.
- **False-positive protection** — show the case where Groq and stylometry disagree and the system backs off to `uncertain`. This is the most interesting design decision.
- **The appeals path** and the fact that it logs for review instead of silently re-running the model.
- **The audit trail** — open `audit_log.json` and walk through a submission entry and an appeal entry side by side.
- **Honesty about limitations** — being clear this is a risk signal, not proof, is a feature.

Possible next steps to mention: human review tooling for appeals, persistent storage instead of a JSON file, and more detection signals to reduce reliance on any single one.
