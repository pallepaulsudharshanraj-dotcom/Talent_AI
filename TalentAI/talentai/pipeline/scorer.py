"""Multi-dimensional resume scoring model (Impact, Brevity, Style, Soft Skills)."""

from dataclasses import dataclass, field
import re
from typing import Dict, List

from talentai.pipeline.nlp_parser import ParsedProfile


ACTION_VERBS = {
    "accelerated", "achieved", "architected", "automated", "built", "created",
    "decreased", "delivered", "deployed", "designed", "developed", "engineered",
    "established", "expanded", "implemented", "improved", "increased", "launched",
    "led", "managed", "mentored", "migrated", "optimized", "orchestrated",
    "reduced", "redesigned", "scaled", "spearheaded", "streamlined", "transformed",
}

SOFT_SKILLS_PATTERNS: Dict[str, re.Pattern[str]] = {
    "Leadership": re.compile(r"\b(?:leadership|led|mentored|managed|supervised|spearheaded|owned)\b", re.IGNORECASE),
    "Communication": re.compile(r"\b(?:communication|presented|stakeholder|documented|technical writing|articulated)\b", re.IGNORECASE),
    "Teamwork": re.compile(r"\b(?:teamwork|collaborated|cross-functional|paired|partnered|agile|scrum)\b", re.IGNORECASE),
    "Problem Solving": re.compile(r"\b(?:problem[- ]solving|troubleshot|debugged|resolved|root cause|analyzed)\b", re.IGNORECASE),
    "Adaptability": re.compile(r"\b(?:adaptability|adaptable|fast[- ]paced|learned|pivoted|versatile)\b", re.IGNORECASE),
    "Critical Thinking": re.compile(r"\b(?:critical thinking|evaluated|strategic|trade-?offs|decision[- ]making)\b", re.IGNORECASE),
}

_QUANTIFIED_METRIC_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?%|\$\s?\d+(?:,\d{3})*(?:\.\d+)?[kKmMbB]?|\b\d+(?:\.\d+)?x\b|\b\d+\+?\s*(?:users|clients|requests|services|engineers|microservices|hours|days|ms|seconds|projects)\b)",
    re.IGNORECASE,
)


@dataclass
class ScoreBreakdown:
    """Multi-dimensional talent score output."""

    impact_score: float
    brevity_score: float
    style_score: float
    soft_skills_score: float
    overall_score: float
    soft_skills_found: List[str] = field(default_factory=list)
    action_verbs_found: List[str] = field(default_factory=list)
    quantified_metrics_count: int = 0
    feedback: List[str] = field(default_factory=list)


def _score_impact(text: str) -> tuple[float, List[str], int]:
    lowered_words = set(re.findall(r"\b[a-z]+\b", text.lower()))
    matched_verbs = sorted(lowered_words.intersection(ACTION_VERBS))
    metrics = _QUANTIFIED_METRIC_RE.findall(text)

    # Up to 50 points for strong action verbs, up to 50 points for quantified outcomes.
    verb_points = min(50.0, len(matched_verbs) * 7.5)
    metric_points = min(50.0, len(metrics) * 10.0)
    return round(min(100.0, verb_points + metric_points), 1), matched_verbs, len(metrics)


def _score_brevity(text: str, word_count: int) -> float:
    # Ideal resume length for screening: 250 - 750 words.
    if word_count <= 0:
        return 0.0
    if 250 <= word_count <= 750:
        length_score = 70.0
    elif 150 <= word_count < 250:
        length_score = 45.0 + ((word_count - 150) / 100.0) * 25.0
    elif 750 < word_count <= 1100:
        length_score = 70.0 - ((word_count - 750) / 350.0) * 25.0
    elif word_count < 150:
        length_score = max(15.0, (word_count / 150.0) * 45.0)
    else:
        length_score = max(20.0, 45.0 - ((word_count - 1100) / 500.0) * 25.0)

    # Concise bullet structure & reasonable average line length (up to 30 pts).
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    bullet_lines = [line for line in lines if re.match(r"^(?:[-*•]|\d+\.)\s+", line)]
    bullet_bonus = min(15.0, len(bullet_lines) * 2.5)

    avg_words_per_line = word_count / max(1, len(lines))
    if 4 <= avg_words_per_line <= 18:
        density_bonus = 15.0
    elif avg_words_per_line <= 26:
        density_bonus = 10.0
    else:
        density_bonus = 5.0

    return round(min(100.0, length_score + bullet_bonus + density_bonus), 1)


def _score_style(text: str, profile: ParsedProfile) -> float:
    score = 0.0

    # Contact completeness (30 points)
    if profile.candidate_name != "Unknown Candidate":
        score += 10.0
    if profile.email:
        score += 10.0
    if profile.phone:
        score += 10.0

    # Section structure (45 points)
    core_sections = {"experience", "education", "skills"}
    found_set = set(profile.sections_found)
    score += len(core_sections.intersection(found_set)) * 12.0
    if "summary" in found_set or "projects" in found_set:
        score += 9.0

    # Formatting hygiene (25 points): multi-line layout & balanced casing
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) >= 8:
        score += 15.0
    elif len(lines) >= 4:
        score += 8.0

    alpha_chars = [c for c in text if c.isalpha()]
    if alpha_chars:
        upper_ratio = sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars)
        if 0.03 <= upper_ratio <= 0.35:
            score += 10.0
        else:
            score += 4.0

    return round(min(100.0, score), 1)


def _score_soft_skills(text: str) -> tuple[float, List[str]]:
    found = [name for name, pattern in SOFT_SKILLS_PATTERNS.items() if pattern.search(text)]
    # 6 categories -> ~16.7 points each, capped at 100.
    score = min(100.0, (len(found) / len(SOFT_SKILLS_PATTERNS)) * 100.0)
    return round(score, 1), found


def score_resume(text: str, word_count: int, profile: ParsedProfile) -> ScoreBreakdown:
    """Compute the 4-dimension resume score and weighted overall talent score."""
    impact_score, matched_verbs, metrics_count = _score_impact(text)
    brevity_score = _score_brevity(text, word_count)
    style_score = _score_style(text, profile)
    soft_skills_score, soft_skills_found = _score_soft_skills(text)

    overall_score = round(
        0.30 * impact_score
        + 0.20 * brevity_score
        + 0.25 * style_score
        + 0.25 * soft_skills_score,
        1,
    )

    feedback: List[str] = []
    if impact_score < 60:
        feedback.append("Add more quantified outcomes (%, $, latency/time savings) and action verbs.")
    if brevity_score < 65:
        feedback.append("Aim for 250-750 words with concise bullet points.")
    if style_score < 70:
        feedback.append("Ensure clear section headers (Experience, Education, Skills) and full contact details.")
    if soft_skills_score < 50:
        feedback.append("Highlight leadership, cross-functional collaboration, and problem-solving examples.")
    if not feedback:
        feedback.append("Strong, well-structured resume with clear impact and balanced skills.")

    return ScoreBreakdown(
        impact_score=impact_score,
        brevity_score=brevity_score,
        style_score=style_score,
        soft_skills_score=soft_skills_score,
        overall_score=overall_score,
        soft_skills_found=soft_skills_found,
        action_verbs_found=matched_verbs,
        quantified_metrics_count=metrics_count,
        feedback=feedback,
    )
