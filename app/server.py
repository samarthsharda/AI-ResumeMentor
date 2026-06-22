from __future__ import annotations

import html
import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
import zlib
from collections import Counter
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree


BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
STATIC_DIR = BASE_DIR / "static"
UPLOAD_DIR = ROOT_DIR / "uploads"
MAX_UPLOAD_BYTES = 8 * 1024 * 1024


ROLE_SKILLS = {
    "sde intern": {
        "python", "java", "javascript", "react", "node.js", "sql", "git",
        "api", "rest", "data structures", "algorithms", "oop", "testing",
        "docker", "authentication", "deployment",
    },
    "data analyst": {
        "sql", "excel", "python", "pandas", "numpy", "power bi", "tableau",
        "statistics", "dashboard", "visualization", "etl", "data cleaning",
        "business intelligence", "reporting",
    },
    "ml engineer": {
        "python", "machine learning", "deep learning", "pandas", "numpy",
        "scikit-learn", "tensorflow", "pytorch", "model deployment", "mlops",
        "feature engineering", "nlp", "computer vision", "docker",
    },
    "backend developer": {
        "python", "java", "node.js", "fastapi", "django", "sql", "postgresql",
        "redis", "api", "rest", "jwt", "docker", "caching", "authentication",
        "deployment", "microservices",
    },
    "frontend developer": {
        "html", "css", "javascript", "typescript", "react", "next.js",
        "responsive design", "accessibility", "state management", "api",
        "testing", "tailwind",
    },
}

STANDARD_HEADINGS = {
    "education", "skills", "projects", "experience", "work experience",
    "certifications", "achievements", "summary", "profile",
}

ACTION_VERBS = {
    "built", "created", "developed", "designed", "implemented", "optimized",
    "improved", "automated", "deployed", "integrated", "analyzed", "led",
    "reduced", "increased", "streamlined", "trained", "tested",
}

STOP_WORDS = {
    "and", "the", "for", "with", "that", "this", "from", "are", "was",
    "were", "you", "your", "will", "have", "has", "using", "into", "our",
    "their", "job", "role", "work", "team", "skill", "skills", "experience",
    "candidate", "resume", "project", "projects",
}


def safe_filename(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._")
    return clean or "resume"


def parse_multipart(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, dict[str, bytes | str]]]:
    match = re.search(r"boundary=(?P<boundary>[^;]+)", content_type)
    if not match:
        raise ValueError("Missing multipart boundary.")
    boundary = match.group("boundary").strip('"').encode()
    fields: dict[str, str] = {}
    files: dict[str, dict[str, bytes | str]] = {}

    for raw_part in body.split(b"--" + boundary):
        part = raw_part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        header_blob, _, payload = part.partition(b"\r\n\r\n")
        headers = header_blob.decode("utf-8", "ignore")
        disposition = re.search(r'name="([^"]+)"(?:;\s*filename="([^"]*)")?', headers)
        if not disposition:
            continue
        name, filename = disposition.group(1), disposition.group(2)
        payload = payload.rstrip(b"\r\n")
        if filename:
            files[name] = {"filename": filename, "content": payload}
        else:
            fields[name] = payload.decode("utf-8", "ignore")
    return fields, files


def extract_docx_text(path: Path) -> str:
    paragraphs: list[str] = []
    with zipfile.ZipFile(path) as archive:
        document_xml = archive.read("word/document.xml")
    root = ElementTree.fromstring(document_xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    for paragraph in root.findall(".//w:p", ns):
        text = "".join(node.text or "" for node in paragraph.findall(".//w:t", ns))
        if text.strip():
            paragraphs.append(text.strip())
    return "\n".join(paragraphs)


def decode_pdf_literal(value: str) -> str:
    value = value.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
    value = re.sub(r"\\[nrtbf]", " ", value)
    return value


def extract_pdf_text(path: Path) -> str:
    data = path.read_bytes()
    chunks: list[bytes] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        stream = match.group(1)
        try:
            chunks.append(zlib.decompress(stream))
        except zlib.error:
            chunks.append(stream)
    searchable = b"\n".join(chunks) if chunks else data
    text_blob = searchable.decode("latin-1", "ignore")
    literals = re.findall(r"\(([^()]*(?:\\.[^()]*)*)\)", text_blob)
    decoded = [decode_pdf_literal(item) for item in literals if len(item.strip()) > 1]
    rough_text = "\n".join(decoded)
    rough_text = re.sub(r"\s{2,}", " ", rough_text)
    return rough_text.strip()


def extract_resume_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return extract_docx_text(path)
    if suffix == ".pdf":
        return extract_pdf_text(path)
    raise ValueError("Only PDF and DOCX files are supported.")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def find_section(text: str, names: set[str]) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return [line for line in lines if normalize(line).strip(":") in names]


def extract_section_lines(text: str, heading_names: set[str]) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    capture = False
    result: list[str] = []
    for line in lines:
        low = normalize(line).strip(":")
        if low in heading_names:
            capture = True
            continue
        if capture and low in STANDARD_HEADINGS:
            break
        if capture:
            result.append(line)
    return result[:12]


def split_skills(text: str) -> list[str]:
    known = set().union(*ROLE_SKILLS.values())
    found = {skill for skill in known if re.search(rf"\b{re.escape(skill)}\b", normalize(text))}
    skills_lines = " ".join(extract_section_lines(text, {"skills", "technical skills"}))
    for token in re.split(r"[,|•\n;/]", skills_lines):
        token = token.strip(" -").lower()
        if 2 < len(token) <= 32 and not token.isdigit():
            found.add(token)
    return sorted(found)


def extract_structured_data(text: str) -> dict[str, object]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    phone = re.search(r"(?:\+?\d[\s-]?){10,14}", text)
    return {
        "contact": {
            "email": email.group(0) if email else "Not found",
            "phone": phone.group(0).strip() if phone else "Not found",
        },
        "education": extract_section_lines(text, {"education"}),
        "skills": split_skills(text),
        "projects": extract_section_lines(text, {"projects", "project experience"}),
        "experience": extract_section_lines(text, {"experience", "work experience", "internship"}),
        "certifications": extract_section_lines(text, {"certifications", "certificates"}),
        "headings_found": find_section(text, STANDARD_HEADINGS),
        "line_count": len(lines),
        "word_count": len(re.findall(r"\b\w+\b", text)),
    }


def ats_review(text: str, filename: str, structured: dict[str, object]) -> dict[str, object]:
    lower = normalize(text)
    headings = {normalize(item).strip(":") for item in structured["headings_found"]}
    issues: list[str] = []
    wins: list[str] = []

    required = {"education", "skills", "projects"}
    missing = sorted(required - headings)
    if missing:
        issues.append(f"Missing important headings: {', '.join(missing)}.")
    else:
        wins.append("Core resume headings are present.")

    table_signals = lower.count("|") + lower.count("\t")
    if table_signals > 5 or "table" in lower:
        issues.append("Possible table-like formatting detected. ATS systems may read this poorly.")
    else:
        wins.append("No strong table-formatting signal found.")

    if any(word in lower for word in ("image", "photo", "logo", "screenshot")):
        issues.append("Possible image/photo references detected. Keep resumes text-first.")

    if structured["word_count"] < 180:
        issues.append("Resume text looks too short or extraction was incomplete.")
    elif structured["word_count"] > 950:
        issues.append("Resume may be too long. Keep it tight for entry-level roles.")
    else:
        wins.append("Resume length looks reasonable.")

    if len(re.findall(r"\d+%|\b\d+x\b|\b\d+\+", text)) < 2:
        issues.append("Very few measurable metrics found. Add numbers wherever possible.")
    else:
        wins.append("Some quantified impact is already present.")

    extension_ok = Path(filename).suffix.lower() in {".pdf", ".docx"}
    if extension_ok:
        wins.append("File format is ATS-compatible.")

    score = max(35, 100 - len(issues) * 10)
    return {"score": min(score, 96), "issues": issues, "wins": wins}


def keyword_counter(text: str) -> Counter:
    words = re.findall(r"[a-zA-Z][a-zA-Z.+#-]{2,}", normalize(text))
    return Counter(word for word in words if word not in STOP_WORDS)


def compare_with_role(text: str, role: str, job_description: str, skills: list[str]) -> dict[str, object]:
    lower_text = normalize(text)
    jd = normalize(job_description)
    role_key = role.lower().strip()
    expected = ROLE_SKILLS.get(role_key, set())
    resume_skills = set(skills)
    jd_keywords = {word for word, count in keyword_counter(job_description).most_common(25) if count >= 1}

    matched_role = sorted(skill for skill in expected if skill in lower_text or skill in resume_skills)
    missing_role = sorted(expected - set(matched_role))
    matched_jd = sorted(word for word in jd_keywords if re.search(rf"\b{re.escape(word)}\b", lower_text))[:20]
    missing_jd = sorted(jd_keywords - set(matched_jd))[:20]

    role_score = (len(matched_role) / max(len(expected), 1)) * 100 if expected else 55
    jd_score = (len(matched_jd) / max(len(jd_keywords), 1)) * 100 if jd_keywords else role_score
    fit = round((role_score * 0.6) + (jd_score * 0.4))

    weak_keywords = [item for item in missing_role[:8] if item not in missing_jd]
    return {
        "target_role": role,
        "fit_percentage": max(10, min(96, fit)),
        "matched_skills": sorted(set(matched_role + matched_jd))[:24],
        "missing_skills": sorted(set(missing_role + missing_jd))[:24],
        "weak_keywords": weak_keywords or missing_jd[:8],
    }


def bullet_lines(text: str) -> list[str]:
    lines = [line.strip(" •-*") for line in text.splitlines()]
    candidates = []
    for line in lines:
        low = normalize(line).strip(":")
        if not 18 <= len(line) <= 180:
            continue
        if low in STANDARD_HEADINGS:
            continue
        if re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", line):
            continue
        if re.search(r"(?:\+?\d[\s-]?){10,14}", line):
            continue
        if low.startswith(("email", "phone", "mobile", "linkedin", "github")):
            continue
        looks_like_bullet = (
            any(low.startswith(verb) for verb in ACTION_VERBS)
            or low.startswith(("made ", "worked on", "helped ", "did "))
            or " using " in low
            or bool(re.search(r"\d+%|\b\d+x\b|\b\d+\+", line))
        )
        if not looks_like_bullet:
            continue
        candidates.append(line)
    return candidates[:8]


def improve_bullet(line: str, role: str, skills: list[str]) -> str:
    skill_hint = ", ".join(skills[:3]) if skills else "relevant technologies"
    clean = line.rstrip(".")
    has_metric = bool(re.search(r"\d+%|\b\d+x\b|\b\d+\+", clean))
    metric = "" if has_metric else ", improving efficiency and clarity by measurable impact"
    if re.match(r"(?i)^(made|did|worked on|created)\b", clean):
        clean = re.sub(r"(?i)^(made|did|worked on|created)\b", "Built", clean, count=1)
    if not any(clean.lower().startswith(verb) for verb in ACTION_VERBS):
        clean = f"Developed {clean[0].lower() + clean[1:] if clean else 'a role-relevant solution'}"
    return f"{clean} using {skill_hint}{metric}."


def rewrite_feedback(text: str, role: str, skills: list[str]) -> list[dict[str, str]]:
    weak = []
    for line in bullet_lines(text):
        low = normalize(line)
        needs_work = (
            not any(low.startswith(verb) for verb in ACTION_VERBS)
            or not re.search(r"\d+%|\b\d+x\b|\b\d+\+", line)
            or any(vague in low for vague in ("made ", "worked on", "helped", "did "))
        )
        if needs_work:
            weak.append({"before": line, "after": improve_bullet(line, role, skills)})
    return weak[:5]


def recruiter_review(structured: dict[str, object], ats: dict[str, object], match: dict[str, object]) -> dict[str, object]:
    strengths = []
    weaknesses = []
    additions = []
    removals = []

    if structured["skills"]:
        strengths.append("Skills section has useful keywords to build on.")
    if structured["projects"]:
        strengths.append("Projects section is present, which is important for student resumes.")
    if ats["score"] >= 75:
        strengths.append("ATS readability is reasonably strong.")
    if match["fit_percentage"] >= 70:
        strengths.append("Resume aligns well with the selected role/JD.")

    if not structured["experience"]:
        weaknesses.append("Experience or internship section is missing or hard to detect.")
    if match["missing_skills"]:
        weaknesses.append("Several role/JD keywords are missing.")
    if ats["issues"]:
        weaknesses.extend(ats["issues"][:2])

    additions.append("Add 2-3 quantified impact points per major project.")
    additions.append("Add missing role keywords only if you genuinely know or have used them.")
    if match["missing_skills"]:
        additions.append(f"Prioritize: {', '.join(match['missing_skills'][:6])}.")
    removals.append("Remove generic lines like 'hardworking', 'quick learner', or vague responsibilities.")
    removals.append("Remove photos, icons, tables, and unnecessary graphics from the resume.")

    final_score = round((ats["score"] * 0.45) + (match["fit_percentage"] * 0.45) + (min(len(structured["skills"]), 12) / 12 * 10))
    return {
        "strong": strengths or ["Resume has a usable base, but sections need clearer signals."],
        "weak": weaknesses or ["Main improvement area is stronger wording and measurable impact."],
        "remove": removals,
        "add": additions,
        "final_score": max(25, min(96, final_score)),
    }


def roadmap(role: str, missing_skills: list[str]) -> list[str]:
    priority = missing_skills[:6]
    role_text = role or "your target role"
    steps = [
        f"Week 1: Tighten resume headings and rewrite weak bullets for {role_text}.",
        f"Week 2: Add one project feature that proves {', '.join(priority[:3]) if priority else 'role-relevant depth'}.",
        "Week 3: Add metrics: response time, users, records processed, accuracy, time saved, or deployment details.",
        "Week 4: Build a GitHub README for your best project with screenshots, setup steps, and impact.",
    ]
    if priority:
        steps.append(f"Next learning focus: {', '.join(priority)}.")
    return steps


def analyze_resume(path: Path, role: str, job_description: str, original_filename: str) -> dict[str, object]:
    text = extract_resume_text(path)
    if len(text.strip()) < 80:
        raise ValueError("Could not extract enough text. Try a text-based PDF or DOCX resume.")
    structured = extract_structured_data(text)
    ats = ats_review(text, original_filename, structured)
    match = compare_with_role(text, role, job_description, structured["skills"])
    rewrites = rewrite_feedback(text, role, structured["skills"])
    recruiter = recruiter_review(structured, ats, match)
    return {
        "filename": original_filename,
        "text_preview": text[:1400],
        "structured": structured,
        "ats": ats,
        "job_match": match,
        "rewrites": rewrites,
        "recruiter_review": recruiter,
        "roadmap": roadmap(role, match["missing_skills"]),
    }


class ResumeMentorHandler(BaseHTTPRequestHandler):
    server_version = "ResumeMentorAI/1.0"

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")

    def send_json(self, payload: dict[str, object], status: int = 200) -> None:
        data = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
        }
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_types.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        route = unquote(self.path.split("?", 1)[0])
        if route == "/":
            self.send_file(STATIC_DIR / "index.html")
            return
        if route.startswith("/static/"):
            requested = (STATIC_DIR / route.removeprefix("/static/")).resolve()
            if STATIC_DIR.resolve() in requested.parents or requested == STATIC_DIR.resolve():
                self.send_file(requested)
                return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if self.path != "/api/analyze":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length > MAX_UPLOAD_BYTES:
            self.send_json({"error": "File is too large. Keep uploads under 8 MB."}, 413)
            return
        try:
            body = self.rfile.read(content_length)
            fields, files = parse_multipart(self.headers.get("Content-Type", ""), body)
            uploaded = files.get("resume")
            if not uploaded:
                raise ValueError("Please upload a PDF or DOCX resume.")
            filename = safe_filename(str(uploaded["filename"]))
            suffix = Path(filename).suffix.lower()
            if suffix not in {".pdf", ".docx"}:
                raise ValueError("Only PDF and DOCX resumes are supported.")

            UPLOAD_DIR.mkdir(exist_ok=True)
            saved_path = UPLOAD_DIR / f"{uuid.uuid4().hex}_{filename}"
            saved_path.write_bytes(uploaded["content"])  # type: ignore[arg-type]
            result = analyze_resume(
                saved_path,
                fields.get("role", "SDE Intern"),
                fields.get("job_description", ""),
                filename,
            )
            self.send_json(result)
        except Exception as exc:
            self.send_json({"error": html.escape(str(exc))}, 400)


def main() -> None:
    host = os.environ.get("RESUMENTOR_HOST", "127.0.0.1")
    port = int(os.environ.get("RESUMENTOR_PORT", "8000"))
    UPLOAD_DIR.mkdir(exist_ok=True)
    with ThreadingHTTPServer((host, port), ResumeMentorHandler) as server:
        print(f"ResumeMentor AI running at http://{host}:{port}")
        print("Local-only mode: no deployment, no paid APIs, no external network calls.")
        server.serve_forever()


if __name__ == "__main__":
    main()
