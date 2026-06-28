import re
import statistics
import json
from collections import Counter
from typing import Dict, Any


def analyze_stylometry(text: str) -> Dict[str, Any]:
    """
    Analyze surface-level stylometric features and return a structured signal.

    Returned structure:
    {
        "signal_name": "stylometric_heuristics",
        "label": "likely_ai" | "likely_human" | "uncertain",
        "score": float between 0.0 and 1.0,
        "reason": "short explanation",
        "features": { ... }
    }
    """
    # Normalize whitespace
    normalized = re.sub(r"\s+", " ", text.strip())

    # Split into sentences (simple heuristic)
    sentences = [s.strip() for s in re.split(r"[.!?]+", normalized) if s.strip()]
    sentence_count = len(sentences)

    # Tokenize words (simple)
    words = re.findall(r"\b\w+\b", normalized.lower())
    word_count = len(words)
    unique_words = len(set(words))

    # Sentence lengths in words
    sentence_lengths = [len(re.findall(r"\b\w+\b", s)) for s in sentences]
    avg_sentence_length = float(statistics.mean(sentence_lengths)) if sentence_lengths else 0.0
    sentence_length_variance = float(statistics.pvariance(sentence_lengths)) if sentence_lengths else 0.0

    # Type-token ratio
    type_token_ratio = (unique_words / word_count) if word_count > 0 else 0.0

    # Repeated word ratio
    repeated_word_ratio = ((word_count - unique_words) / word_count) if word_count > 0 else 0.0

    # Heuristic checks (AI-like points)
    # 1) Low sentence-length variance (uniform sentences)
    var_norm = sentence_length_variance / (avg_sentence_length + 1e-6)
    low_variance = sentence_count >= 2 and var_norm < 0.5

    # 2) Low type-token ratio -> low diversity
    low_ttr = word_count >= 20 and type_token_ratio < 0.5

    # 3) High repeated-word ratio
    high_repeats = word_count >= 10 and repeated_word_ratio > 0.20

    ai_points = int(low_variance) + int(low_ttr) + int(high_repeats)

    # Label decision
    if ai_points >= 2:
        label = "likely_ai"
    elif ai_points == 0:
        label = "likely_human"
    else:
        label = "uncertain"

    score = round(ai_points / 3.0, 2)

    reasons = []
    if low_variance:
        reasons.append("low sentence-length variance")
    if low_ttr:
        reasons.append("low type-token ratio")
    if high_repeats:
        reasons.append("high repeated-word ratio")

    reason = (" and ".join(reasons) + ".") if reasons else "No strong stylometric AI signals detected."

    features = {
        "sentence_count": sentence_count,
        "word_count": word_count,
        "avg_sentence_length": round(avg_sentence_length, 2),
        "sentence_length_variance": round(sentence_length_variance, 2),
        "type_token_ratio": round(type_token_ratio, 3),
        "repeated_word_ratio": round(repeated_word_ratio, 3),
    }

    return {
        "signal_name": "stylometric_heuristics",
        "label": label,
        "score": float(score),
        "reason": reason,
        "features": features,
    }


# Temporary test block
if __name__ == "__main__":
    sample_texts = [
        "The sun dipped below the horizon, painting the sky in hues of amber and rose. I sat on the porch, coffee in hand, watching the neighborhood slowly go quiet.",
        "Artificial intelligence is transforming industries by improving efficiency, automating workflows, and enabling organizations to make data-driven decisions at scale.",
        "I was late. Again. My shoes were wet, my phone was dead, and somehow the bus driver still waved at me like this was normal."
    ]

    for i, t in enumerate(sample_texts, 1):
        result = analyze_stylometry(t)
        print(f"Sample {i} result:")
        print(json.dumps(result, indent=2))
        print("-" * 60)
