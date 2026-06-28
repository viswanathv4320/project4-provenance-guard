import json
import os
import re
import statistics
from datetime import datetime, timezone
from typing import Dict, Any
from uuid import uuid4

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)

try:
    from groq import Groq
except ImportError:
    Groq = None


LOG_FILE = "audit_log.json"


def generate_content_id() -> str:
    return str(uuid4())


def get_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_log() -> list:
    if not os.path.exists(LOG_FILE):
        return []

    with open(LOG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def write_log(entry: Dict[str, Any]) -> None:
    entries = read_log()
    entries.append(entry)

    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2)


def clean_model_json(raw_text: str) -> str:
    raw_text = raw_text.strip()

    if raw_text.startswith("```json"):
        raw_text = raw_text.replace("```json", "", 1).replace("```", "", 1).strip()
    elif raw_text.startswith("```"):
        raw_text = raw_text.replace("```", "", 1).replace("```", "", 1).strip()

    return raw_text


def classify_with_groq(text: str) -> Dict[str, Any]:
    """
    First detection signal: Groq LLM classifier.

    Returns:
    {
        "signal_name": "groq_llm",
        "label": "likely_ai" | "likely_human" | "uncertain",
        "score": float between 0 and 1,
        "reason": "short explanation"
    }
    """
    api_key = os.getenv("GROQ_API_KEY")

    if not api_key or Groq is None:
        return {
            "signal_name": "groq_llm",
            "label": "uncertain",
            "score": 0.5,
            "reason": "Groq is not available; returning an uncertain result."
        }

    client = Groq(api_key=api_key)

    prompt = f"""
You are a careful text provenance classifier.

Classify the submitted text as one of:
- likely_ai
- likely_human
- uncertain

Return valid JSON only using this exact format:
{{
  "label": "likely_ai",
  "score": 0.78,
  "reason": "Short explanation here."
}}

Rules:
- score must be between 0.0 and 1.0
- use likely_ai only when the text strongly appears AI-generated
- use likely_human only when the text strongly appears human-written
- use uncertain when evidence is mixed or weak
- reason should be one short sentence

Submitted text:
{text}
"""

    try:
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": "You classify text provenance and return JSON only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=200,
        )

        raw_text = response.choices[0].message.content or "{}"
        parsed = json.loads(clean_model_json(raw_text))

        label = parsed.get("label", "uncertain")
        score = float(parsed.get("score", 0.5))
        reason = str(parsed.get("reason", "No reason provided."))

        if label not in {"likely_ai", "likely_human", "uncertain"}:
            label = "uncertain"

        score = max(0.0, min(1.0, score))

        return {
            "signal_name": "groq_llm",
            "label": label,
            "score": round(score, 2),
            "reason": reason,
        }

    except Exception as e:
        return {
            "signal_name": "groq_llm",
            "label": "uncertain",
            "score": 0.5,
            "reason": f"Groq request failed: {str(e)}",
        }


def analyze_stylometry(text: str) -> Dict[str, Any]:
    """
    Stylometric heuristics (surface-level structural features).
    Returns:
    {
        "signal_name": "stylometric_heuristics",
        "label": "likely_ai" | "likely_human" | "uncertain",
        "score": float between 0 and 1,
        "reason": "short explanation",
        "features": { ... }
    }
    """
    normalized = re.sub(r"\s+", " ", text.strip())

    sentences = [s.strip() for s in re.split(r"[.!?]+", normalized) if s.strip()]
    sentence_count = len(sentences)

    words = re.findall(r"\b\w+\b", normalized.lower())
    total_words = len(words)
    unique_words = len(set(words))

    sentence_lengths = []
    for s in sentences:
        tokens = re.findall(r"\b\w+\b", s)
        sentence_lengths.append(len(tokens))

    avg_sentence_length = float(statistics.mean(sentence_lengths)) if sentence_lengths else 0.0
    sentence_length_variance = float(statistics.pvariance(sentence_lengths)) if sentence_lengths else 0.0

    type_token_ratio = (unique_words / total_words) if total_words > 0 else 0.0

    punct_chars = re.findall(r"[^\w\s]", text)
    total_non_space = len(re.sub(r"\s", "", text))
    punctuation_density = (len(punct_chars) / total_non_space) if total_non_space > 0 else 0.0

    repeated_word_ratio = ((total_words - unique_words) / total_words) if total_words > 0 else 0.0

    ttr_score = 1.0 - min(1.0, type_token_ratio)
    repeated_score = min(1.0, repeated_word_ratio * 2.0)
    variance_norm = sentence_length_variance / (sentence_length_variance + avg_sentence_length + 1e-6)
    uniformity_score = 1.0 - variance_norm
    punctuation_score = 1.0 - min(1.0, punctuation_density / 0.10)

    stylometric_ai_score = (
        0.40 * ttr_score
        + 0.30 * repeated_score
        + 0.20 * uniformity_score
        + 0.10 * punctuation_score
    )
    stylometric_ai_score = max(0.0, min(1.0, stylometric_ai_score))

    if stylometric_ai_score >= 0.75:
        label = "likely_ai"
        reason = "Surface features suggest AI-like patterns."
    elif stylometric_ai_score <= 0.25:
        label = "likely_human"
        reason = "Surface features suggest human-written text."
    else:
        label = "uncertain"
        reason = "Stylometric signals are mixed or weak."

    features = {
        "sentence_count": sentence_count,
        "word_count": total_words,
        "avg_sentence_length": round(avg_sentence_length, 2),
        "sentence_length_variance": round(sentence_length_variance, 2),
        "type_token_ratio": round(type_token_ratio, 3),
        "punctuation_density": round(punctuation_density, 4),
        "repeated_word_ratio": round(repeated_word_ratio, 3),
    }

    # Map stylometric internal score to a moderate confidence value for the label
    # - likely_ai -> ~0.70
    # - likely_human -> ~0.70
    # - uncertain -> ~0.55
    if label == "likely_ai":
        conf_score = 0.70
    elif label == "likely_human":
        conf_score = 0.70
    else:
        conf_score = 0.55

    # Ensure we never report very high confidence from stylometry alone
    conf_score = max(0.0, min(0.9, conf_score))

    return {
        "signal_name": "stylometric_heuristics",
        "label": label,
        "score": round(conf_score, 2),
        "reason": reason,
        "features": features,
    }


def generate_transparency_label(attribution: str, confidence: float) -> str:
    """Return a simple transparency label based on attribution and confidence."""
    if attribution == "likely_ai" and confidence >= 0.75:
        return (
            "This content was flagged as likely AI-generated. Our system found strong AI-like patterns, "
            "but this result is not a guarantee. The creator may appeal this classification."
        )

    if attribution == "likely_human" and confidence >= 0.75:
        return (
            "This content was flagged as likely human-written. Our system found strong human-writing patterns, "
            "but this result is not a guarantee."
        )

    return (
        "The origin of this content is unclear. Our system found mixed signals, so this content should not "
        "be treated as definitely AI-generated or definitely human-written."
    )


def combine_signals(groq_signal: Dict[str, Any], stylometry_signal: Dict[str, Any]) -> Dict[str, Any]:
    """
    Combine Groq and stylometry signals using weights.
    """
    groq_label = groq_signal.get("label", "uncertain")
    groq_score = float(groq_signal.get("score", 0.5))

    styl_label = stylometry_signal.get("label", "uncertain")
    styl_score = float(stylometry_signal.get("score", 0.5))

    def signal_probs(label: str, score: float):
        if label == "likely_ai":
            return score, 1.0 - score
        if label == "likely_human":
            return 1.0 - score, score
        return 0.5, 0.5

    groq_ai, groq_human = signal_probs(groq_label, groq_score)
    styl_ai, styl_human = signal_probs(styl_label, styl_score)

    groq_weight = 0.65
    stylometry_weight = 0.35

    weighted_ai = groq_weight * groq_ai + stylometry_weight * styl_ai
    weighted_human = groq_weight * groq_human + stylometry_weight * styl_human

    # Default
    attribution = "uncertain"
    reason = "Signals are mixed or not strong enough."

    # Apply thresholds and false-positive protections
    if weighted_ai >= 0.75:
        # Do not allow stylometry alone to force AI; require Groq support or very strong Groq
        if groq_label == "likely_ai" and styl_label == "likely_ai":
            attribution = "likely_ai"
            reason = "Both Groq and stylometry strongly indicate AI."
        elif groq_label == "likely_ai" and styl_label == "likely_human":
            if groq_score > 0.90:
                attribution = "likely_ai"
                reason = "Groq is extremely confident despite stylometry conflict."
            else:
                attribution = "uncertain"
                reason = "Groq indicates AI but stylometry indicates human; conflict prevents AI attribution."
        elif groq_label == "likely_ai" and styl_label != "likely_human":
            attribution = "likely_ai"
            reason = "Groq indicates AI and stylometry does not contradict."
        else:
            # Fallback to AI if weighted score strongly favors it
            attribution = "likely_ai"
            reason = "Weighted score strongly favors AI."
    elif weighted_human >= 0.75:
        attribution = "likely_human"
        reason = "Weighted signals strongly favor human-written."
    else:
        attribution = "uncertain"
        reason = "Signals are mixed or not strong enough to make a definitive attribution."

    confidence = round(max(weighted_ai, weighted_human), 2)

    return {
        "attribution": attribution,
        "confidence": confidence,
        "weighted_ai_score": round(weighted_ai, 3),
        "weighted_human_score": round(weighted_human, 3),
        "signals": {
            "groq_llm": groq_signal,
            "stylometric_heuristics": stylometry_signal,
        },
        "reason": reason,
    }


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/log")
def get_log():
    entries = read_log()
    return jsonify({"entries": entries[-10:]})


@app.post("/appeal")
def submit_appeal():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400

    content_id = data.get("content_id")
    creator_reasoning = data.get("creator_reasoning")

    if not isinstance(content_id, str) or not content_id.strip():
        return jsonify({"error": "Field 'content_id' is required and must be non-empty."}), 400

    if not isinstance(creator_reasoning, str) or not creator_reasoning.strip():
        return jsonify({"error": "Field 'creator_reasoning' is required and must be non-empty."}), 400

    content_id = content_id.strip()
    creator_reasoning = creator_reasoning.strip()

    original_entry = None
    for entry in reversed(read_log()):
        if entry.get("content_id") == content_id and entry.get("event_type") != "appeal":
            original_entry = entry
            break

    if original_entry is None:
        return jsonify({"error": "No submission found for the provided content_id."}), 404

    appeal_entry = {
        "event_type": "appeal",
        "content_id": content_id,
        "creator_id": original_entry.get("creator_id"),
        "appeal_reasoning": creator_reasoning,
        "timestamp": get_timestamp(),
        "previous_attribution": original_entry.get("attribution"),
        "previous_confidence": original_entry.get("confidence"),
        "status": "under_review",
    }

    write_log(appeal_entry)

    return jsonify({
        "content_id": content_id,
        "status": "under_review",
        "message": "Appeal submitted successfully.",
    }), 200


@app.post("/submit")
@limiter.limit("10 per minute;100 per day")
def submit_text():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400

    text = data.get("text")
    creator_id = data.get("creator_id")

    if not isinstance(text, str) or not text.strip():
        return jsonify({"error": "Field 'text' is required and must be non-empty."}), 400

    if not isinstance(creator_id, str) or not creator_id.strip():
        return jsonify({"error": "Field 'creator_id' is required and must be non-empty."}), 400

    title = data.get("title", "")
    content_id = generate_content_id()

    groq_signal = classify_with_groq(text)
    stylometry_signal = analyze_stylometry(text)
    combined = combine_signals(groq_signal, stylometry_signal)

    transparency_label = generate_transparency_label(
        combined["attribution"],
        combined["confidence"],
    )

    response = {
        "content_id": content_id,
        "creator_id": creator_id,
        "title": title,
        "attribution": combined["attribution"],
        "confidence": combined["confidence"],
        "label": transparency_label,
        "signals": combined["signals"],
        "status": "classified",
    }

    log_entry = {
        "event_type": "submission",
        "content_id": content_id,
        "creator_id": creator_id,
        "timestamp": get_timestamp(),
        "attribution": combined["attribution"],
        "confidence": combined["confidence"],
        "label": transparency_label,
        "llm_score": groq_signal.get("score"),
        "weighted_ai_score": combined.get("weighted_ai_score"),
        "weighted_human_score": combined.get("weighted_human_score"),
        "stylometry_score": stylometry_signal.get("score"),
        "signals_used": ["groq_llm", "stylometric_heuristics"],
        "status": "classified",
    }

    write_log(log_entry)

    return jsonify(response), 200


if __name__ == "__main__":
    # If RUN_SIGNAL_TESTS=1, run a quick local test of the combined signals and exit.
    if os.getenv("RUN_SIGNAL_TESTS") == "1":
        def run_confidence_tests():
            samples = [
                (
                    "Clearly-AI",
                    "Artificial intelligence represents a transformative paradigm shift in modern society. "
                    "It is important to note that while the benefits of AI are numerous, it is equally essential to consider the ethical implications. "
                    "Furthermore, stakeholders across various sectors must collaborate to ensure responsible deployment."
                ),
                (
                    "Clearly-Human",
                    "ok so i finally tried that new ramen place downtown and honestly? underwhelming. the broth was fine but they put WAY too much sodium in it and i was thirsty for like three hours after. my friend got the spicy version and said it was better. probably won't go back unless someone drags me there"
                ),
                (
                    "Borderline-Formal-Human",
                    "The relationship between monetary policy and asset price inflation has been extensively studied in the literature. Central banks face a fundamental tension between their mandate for price stability and the unintended consequences of prolonged low interest rates on equity and real estate valuations."
                ),
                (
                    "Borderline-Edited-AI",
                    "I've been thinking a lot about remote work lately. There are genuine tradeoffs — flexibility and no commute on one side, isolation and blurred work-life boundaries on the other. Studies show productivity varies widely by individual and role type."
                ),
            ]

            for name, text in samples:
                groq_sig = classify_with_groq(text)
                styl_sig = analyze_stylometry(text)
                combined = combine_signals(groq_sig, styl_sig)

                print(f"\nSample: {name}")
                print("Attribution:", combined["attribution"]) 
                print("Confidence:", combined["confidence"]) 
                print("Groq:", groq_sig.get("label"), groq_sig.get("score"))
                print("Stylometry:", styl_sig.get("label"), styl_sig.get("score"))
                print("Weighted AI:", combined.get("weighted_ai_score"))
                print("Weighted Human:", combined.get("weighted_human_score"))

        run_confidence_tests()
    else:
        port = int(os.getenv("PORT", "5050"))
        app.run(debug=True, host="0.0.0.0", port=port)
