import json
import logging
import re

from job_tracker.models import MatchResult

logger = logging.getLogger(__name__)

try:
    import google.generativeai as genai
except Exception:  # pragma: no cover - import guard
    genai = None


class MatchingService:
    def __init__(self, gemini_api_key: str = "") -> None:
        self._gemini_api_key = gemini_api_key

    def score(self, resume_text: str, job_description: str) -> MatchResult:
        if not resume_text.strip() or not job_description.strip():
            logger.warning("Cannot score because resume or description is empty.")
            return MatchResult(score=0, missing_keywords=[], rationale="Missing input text.")

        if self._gemini_api_key and genai is not None:
            try:
                return self._score_with_gemini(resume_text, job_description)
            except Exception as exc:
                logger.exception("Gemini scoring failed, using fallback scoring: %s", exc)

        return self._score_with_keyword_overlap(resume_text, job_description)

    def _score_with_gemini(self, resume_text: str, job_description: str) -> MatchResult:
        genai.configure(api_key=self._gemini_api_key)
        model = genai.GenerativeModel("gemini-1.5-flash")
        prompt = (
            "Compare resume text and job description. Return only valid JSON with keys: "
            "score (0-100 integer), missing_keywords (list of strings), rationale (string).\n\n"
            f"Resume:\n{resume_text}\n\nJob Description:\n{job_description}"
        )
        response = model.generate_content(prompt)
        payload = _safe_json_load(getattr(response, "text", ""))
        try:
            score = int(payload.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        score = max(0, min(100, score))
        missing_keywords = payload.get("missing_keywords", [])
        if not isinstance(missing_keywords, list):
            missing_keywords = []
        rationale = str(payload.get("rationale", "Scored by Gemini model."))
        return MatchResult(score=score, missing_keywords=missing_keywords, rationale=rationale)

    def _score_with_keyword_overlap(self, resume_text: str, job_description: str) -> MatchResult:
        resume_tokens = _tokenize(resume_text)
        job_tokens = _tokenize(job_description)
        if not job_tokens:
            return MatchResult(score=0, missing_keywords=[], rationale="No tokens in job description.")

        overlap = resume_tokens.intersection(job_tokens)
        score = int((len(overlap) / len(job_tokens)) * 100)
        missing = sorted(list(job_tokens - resume_tokens))[:8]
        return MatchResult(
            score=score,
            missing_keywords=missing,
            rationale="Scored using local keyword overlap fallback.",
        )


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z0-9+#]{2,}", text.lower())
    return set(words)


def _safe_json_load(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        logger.warning("Gemini returned non-JSON payload; falling back to default schema.")
        return {"score": 0, "missing_keywords": [], "rationale": "Gemini output was not valid JSON."}
