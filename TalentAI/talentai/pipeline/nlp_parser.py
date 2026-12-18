"""Regex-based NLP engine for extracting candidate profile data and 24-skill matches."""

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional


# Canonical 24-skill technical vocabulary with case-insensitive regex patterns.
SKILL_VOCABULARY: Dict[str, str] = {
    "Python": r"\bpython\b",
    "Java": r"\bjava\b(?!script)",
    "JavaScript": r"\b(?:javascript|js)\b",
    "TypeScript": r"\b(?:typescript|ts)\b",
    "C++": r"(?<![\w.])c\+\+(?![\w])",
    "C#": r"(?<![\w.])c#(?![\w])",
    "Go": r"\b(?:golang|go)\b",
    "SQL": r"\b(?:sql|mysql|postgresql|postgres|sqlite)\b",
    "NoSQL": r"\b(?:nosql|mongodb|dynamodb|cassandra|redis)\b",
    "HTML/CSS": r"\b(?:html5?|css3?|tailwind\s*css)\b",
    "React": r"\breact(?:\.js|js)?\b",
    "Angular": r"\bangular(?:js)?\b",
    "Node.js": r"\bnode(?:\.js|js)\b",
    "Flask": r"\bflask\b",
    "Django": r"\bdjango\b",
    "FastAPI": r"\bfastapi\b",
    "AWS": r"\b(?:aws|amazon web services|ec2|s3|rds|lambda|iam|cloudwatch)\b",
    "Docker": r"\bdocker\b",
    "Kubernetes": r"\b(?:kubernetes|k8s)\b",
    "Terraform": r"\bterraform\b",
    "Linux": r"\b(?:linux|ubuntu|bash|shell scripting)\b",
    "Git": r"\b(?:git|github|gitlab)\b",
    "Machine Learning": r"\b(?:machine learning|ml|scikit-learn|tensorflow|pytorch|nlp)\b",
    "CI/CD": r"\b(?:ci/cd|cicd|github actions|jenkins|gitlab ci)\b",
}

if len(SKILL_VOCABULARY) != 24:
    raise RuntimeError(f"Expected 24 skills in vocabulary, got {len(SKILL_VOCABULARY)}")

_COMPILED_SKILLS: Dict[str, re.Pattern[str]] = {
    skill: re.compile(pattern, re.IGNORECASE)
    for skill, pattern in SKILL_VOCABULARY.items()
}

_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)

# Matches international/US/India phone numbers while avoiding 4-digit year ranges.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{3,5}[\s.-]?)\d{3,4}[\s.-]?\d{3,4}(?!\d)"
)

_SECTION_PATTERNS: Dict[str, re.Pattern[str]] = {
    "summary": re.compile(r"^\s*(?:summary|profile|objective|about\s+me)\b", re.IGNORECASE | re.MULTILINE),
    "experience": re.compile(r"^\s*(?:experience|work\s+experience|employment|career\s+history)\b", re.IGNORECASE | re.MULTILINE),
    "education": re.compile(r"^\s*(?:education|academic|qualifications)\b", re.IGNORECASE | re.MULTILINE),
    "skills": re.compile(r"^\s*(?:skills|technical\s+skills|core\s+competencies|technologies)\b", re.IGNORECASE | re.MULTILINE),
    "projects": re.compile(r"^\s*(?:projects|key\s+projects)\b", re.IGNORECASE | re.MULTILINE),
    "certifications": re.compile(r"^\s*(?:certifications?|licenses?)\b", re.IGNORECASE | re.MULTILINE),
}

_HEADER_NOISE = {
    "resume",
    "curriculum vitae",
    "cv",
    "confidential",
    "profile",
    "summary",
    "contact",
    "contact information",
    "skills",
    "experience",
    "education",
}


@dataclass
class ParsedProfile:
    """Structured candidate information extracted by the regex NLP engine."""

    candidate_name: str
    email: Optional[str]
    phone: Optional[str]
    skills: List[str] = field(default_factory=list)
    skill_coverage_pct: float = 0.0
    sections_found: List[str] = field(default_factory=list)


def extract_email(text: str) -> Optional[str]:
    """Return the first valid email address found in the resume text."""
    match = _EMAIL_RE.search(text)
    return match.group(0) if match else None


def extract_phone(text: str) -> Optional[str]:
    """Return the first plausible phone number (10-15 digits) found in the text."""
    for match in _PHONE_RE.finditer(text):
        candidate = match.group(0).strip()
        digits = re.sub(r"\D", "", candidate)
        if 10 <= len(digits) <= 15:
            return candidate
    return None


def extract_skills(text: str) -> List[str]:
    """Identify all matching technical skills from the 24-skill vocabulary."""
    matched: List[str] = []
    for skill_name, pattern in _COMPILED_SKILLS.items():
        if pattern.search(text):
            matched.append(skill_name)
    return matched


def extract_candidate_name(text: str, email: Optional[str] = None) -> str:
    """Heuristically extract the candidate's full name from top resume lines."""
    explicit_label = re.search(r"^\s*(?:name|candidate)\s*[:\-]\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
    if explicit_label:
        raw_name = explicit_label.group(1).strip().split("|")[0].strip()
        if 2 <= len(raw_name.split()) <= 4:
            return raw_name.title() if raw_name.isupper() else raw_name

    lines = [line.strip() for line in text.splitlines()[:12] if line.strip()]
    for line in lines:
        # Handle pipe/bullet separated header lines like "Jane Doe | jane@example.com"
        first_segment = re.split(r"[|•·]", line)[0].strip()
        lowered = first_segment.lower()

        if not first_segment or lowered in _HEADER_NOISE:
            continue
        if "@" in first_segment or "http" in lowered or "www." in lowered:
            continue
        if re.search(r"\d", first_segment):
            continue

        words = first_segment.split()
        if not (2 <= len(words) <= 4):
            continue

        if all(re.fullmatch(r"[A-Za-z][A-Za-z.'-]*", word) for word in words):
            # Avoid picking a skill list line as a candidate name.
            if len(extract_skills(first_segment)) >= 2:
                continue
            return first_segment.title() if first_segment.isupper() else first_segment

    if email:
        local_part = email.split("@", 1)[0]
        tokens = [t for t in re.split(r"[._-]+", local_part) if t.isalpha()]
        if len(tokens) >= 2:
            return " ".join(t.capitalize() for t in tokens[:3])

    return "Unknown Candidate"


def detect_sections(text: str) -> List[str]:
    """Detect standard resume sections present in the document."""
    return [name for name, pattern in _SECTION_PATTERNS.items() if pattern.search(text)]


def parse_resume_text(text: str) -> ParsedProfile:
    """Run all regex NLP extractors and return a structured ParsedProfile."""
    email = extract_email(text)
    phone = extract_phone(text)
    candidate_name = extract_candidate_name(text, email=email)
    skills = extract_skills(text)
    sections = detect_sections(text)
    coverage = round((len(skills) / len(SKILL_VOCABULARY)) * 100.0, 1)

    return ParsedProfile(
        candidate_name=candidate_name,
        email=email,
        phone=phone,
        skills=skills,
        skill_coverage_pct=coverage,
        sections_found=sections,
    )
