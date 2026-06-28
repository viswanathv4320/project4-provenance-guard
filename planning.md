# Provenance Guard Planning

Provenance Guard is a backend system that helps creative platforms check whether submitted text is likely human-written, AI-generated, or uncertain. The system uses multiple detection signals, combines them into a confidence score, and returns a plain-English transparency label for readers. It also keeps an audit log of decisions and gives creators a way to appeal if they believe their work was misclassified.

## Architecture

A creator submits text through the `POST /submit` endpoint. The API first checks that the text is present and valid. It also applies rate limiting so the system cannot be spammed with too many requests.

After validation, the text goes into the detection pipeline. The pipeline uses two signals. The first signal is an LLM-based classifier using Groq, which judges whether the writing seems human-written, AI-generated, or uncertain. The second signal is a stylometric analyzer, which checks measurable writing patterns such as sentence length variation, vocabulary diversity, and punctuation use.

The confidence scoring component combines both signal outputs into one final result. Instead of forcing every text into a simple AI or human decision, the system returns a confidence score. High confidence means the signals strongly agree. Lower confidence means the system is uncertain.

The label generator then turns the result into a plain-English transparency label for readers. The label says whether the text is likely AI-generated, likely human-written, or uncertain.

Finally, the system saves the decision in an audit log, including the content ID, signals used, confidence score, final label, timestamp, and status. The API then returns a JSON response with the result, confidence score, label text, and content ID.

If a creator disagrees with the result, they can submit an appeal through `POST /appeal`. The system records their reason, updates the content status to `under_review`, and adds the appeal to the audit log.

## Architecture Diagram

## Architecture Diagram

### Submission Flow

```text
User submits text
      |
      | raw text, creator_id, title
      v
POST /submit
      |
      | validated text
      v
Rate limiter
      |
      | allowed request
      v
Signal 1: Groq LLM classifier
      |
      | LLM result + LLM confidence
      v
Signal 2: Stylometric heuristics
      |
      | heuristic score + measured text features
      v
Confidence scoring
      |
      | combined result + final confidence score
      v
Transparency label generator
      |
      | plain-English label text
      v
Audit log
      |
      | content ID, signals, confidence, label, timestamp, status
      v
JSON response to user
      |
      | result, confidence, label, content_id, status
      v
Reader sees transparency label
```

### Appeal Flow

```text
Creator disagrees with result
      |
      | content_id, creator_id, appeal reason
      v
POST /appeal
      |
      | original content decision found
      v
Status update
      |
      | status changed to under_review
      v
Audit log
      |
      | appeal reason, content_id, timestamp, new status
      v
JSON response to creator
      |
      | appeal confirmation + under_review status
      v
Content marked as under review
```


## Detection Signals

### Signal 1: LLM-Based Classification

This signal uses Groq to judge whether the submitted text appears human-written, AI-generated, or uncertain.

It measures the overall style, tone, flow, word choice, and structure of the writing. This is useful because AI-generated writing can sometimes sound overly polished, generic, repetitive, or evenly structured. Human writing may contain more personal voice, uneven phrasing, or natural variation.

Blind spot: This signal is not perfect because strong human writers may sound polished, and AI text can be edited to sound more human. The LLM may also make mistakes because it is judging patterns, not proving authorship.

### Signal 2: Stylometric Heuristics

This signal uses Python rules to measure writing patterns such as sentence length variation, vocabulary diversity, punctuation density, and repeated word usage.

It measures the structure of the text instead of the meaning. This is useful because AI-generated writing may have more uniform sentence lengths, smoother structure, and less natural variation. Human writing often has more irregularity in sentence length, punctuation, and vocabulary choices.

Blind spot: This signal cannot understand context, creativity, or meaning. A short text may not give enough data, and some human writing may look statistically “AI-like” if it is very polished or formal.


## Uncertainty Representation

How scores are combined and what thresholds mean.

## Transparency Label Design

Exact text for:
- likely AI
- likely human
- uncertain

## Appeals Workflow

How a creator contests a result.

## Anticipated Edge Cases

### False Positive Scenario

A false positive happens when the system labels a human writer’s work as likely AI-generated. This is a serious problem because it can hurt the creator’s reputation and make readers doubt original work.

To reduce this risk, the system should not mark content as high-confidence AI unless both detection signals strongly agree. If the Groq classifier says the text looks AI-generated but the stylometric score is mixed, the final confidence should stay lower. In that case, the system should use the uncertain label instead of making a strong AI claim.

For example, if a human writer submits a very polished short story, the LLM signal may think it looks AI-generated because the writing is clean and structured. However, the stylometric signal may show natural sentence variation and vocabulary diversity. Since the signals disagree, the final confidence score should reflect uncertainty rather than giving a harsh classification.

The reader-facing label should avoid blaming the creator. For uncertain cases, the label can say: “The origin of this content is unclear. Our system found mixed signals, so this content should not be treated as definitely AI-generated or definitely human-written.”

If the creator disagrees with the result, they can submit an appeal through `POST /appeal`. The appeal captures the creator’s explanation, connects it to the original content ID, updates the content status to `under_review`, and records the appeal in the audit log. This gives the creator a clear path to challenge the decision instead of being stuck with an incorrect label.


## API Surface

### `POST /submit`

Accepts a piece of text and runs the attribution analysis.

Request:

```json
{
  "creator_id": "creator_123",
  "title": "My Poem",
  "text": "The submitted poem or story text goes here."
}
```

Returns:

```json
{
  "content_id": "content_001",
  "result": "uncertain",
  "confidence": 0.62,
  "label": "The origin of this content is unclear. Our system found mixed signals, so this content should not be treated as definitely AI-generated or definitely human-written.",
  "status": "active"
}
```

### `POST /appeal`

Allows a creator to contest a classification.

Request:

```json
{
  "content_id": "content_001",
  "creator_id": "creator_123",
  "reason": "I wrote this myself and can provide drafts or notes if needed."
}
```

Returns:

```json
{
  "content_id": "content_001",
  "status": "under_review",
  "message": "Appeal submitted successfully."
}
```

### `GET /log`

Returns recent audit log entries for testing and documentation.

Returns:

```json
[
  {
    "content_id": "content_001",
    "event_type": "submission",
    "result": "uncertain",
    "confidence": 0.62,
    "signals_used": ["groq_llm", "stylometric_heuristics"],
    "status": "active",
    "timestamp": "2026-06-26T15:30:00"
  },
  {
    "content_id": "content_001",
    "event_type": "appeal",
    "reason": "I wrote this myself and can provide drafts or notes if needed.",
    "status": "under_review",
    "timestamp": "2026-06-26T15:35:00"
  }
]
```

### `GET /health`

Checks whether the API is running.

Returns:

```json
{
  "status": "ok"
}
```

## False Positive Scenario

A false positive happens when the system labels a human writer’s work as likely AI-generated. This is a serious problem because it can hurt the creator’s reputation and make readers doubt original work.

To reduce this risk, the system should not mark content as high-confidence AI unless both detection signals strongly agree. If the Groq classifier says the text looks AI-generated but the stylometric score is mixed, the final confidence should stay lower. In that case, the system should use the uncertain label instead of making a strong AI claim.

For example, if a human writer submits a very polished short story, the LLM signal may think it looks AI-generated because the writing is clean and structured. However, the stylometric signal may show natural sentence variation and vocabulary diversity. Since the signals disagree, the final confidence score should reflect uncertainty rather than giving a harsh classification.

The reader-facing label should avoid blaming the creator. For uncertain cases, the label can say: “The origin of this content is unclear. Our system found mixed signals, so this content should not be treated as definitely AI-generated or definitely human-written.”

If the creator disagrees with the result, they can submit an appeal through `POST /appeal`. The appeal captures the creator’s explanation, connects it to the original content ID, updates the content status to `under_review`, and records the appeal in the audit log. This gives the creator a clear path to challenge the decision instead of being stuck with an incorrect label.


## AI Tool Plan

### M3: Submission Endpoint + First Signal

I will provide the AI tool with my architecture diagram, API surface, and detection signals section. I will ask it to generate a Flask app skeleton with a POST /submit endpoint and the first detection signal using Groq.

The /submit endpoint should accept creator_id, title, and text. It should validate that text is present, call the Groq LLM classifier, and return a structured JSON response with the content ID, result, confidence score, signal details, and status.

I will verify the output by running the Flask app locally and testing /health and /submit with a few sample texts. I will check that missing text returns a 400 error and that valid text returns a signal result with a label, score, and reason.

### M4: Second Signal + Confidence Scoring

I will provide the AI tool with my detection signals section, uncertainty representation section, and architecture diagram. I will ask it to generate the stylometric heuristic signal and the confidence scoring function that combines the Groq LLM signal with the stylometric signal.

The stylometric signal will measure sentence length variation, vocabulary diversity, punctuation density, and repeated word usage. The final scoring logic will weight the Groq signal more heavily than stylometry because Groq evaluates overall writing style and meaning, while stylometry only checks surface-level patterns.

I will verify this milestone by testing several inputs through `/submit` and checking that the response includes both signal outputs, a combined attribution result, and a final confidence score. I will also check `/log` to confirm that both signal scores are saved in the audit log.

M5: labels + appeal + audit/rate limiting


