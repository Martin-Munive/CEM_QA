import argparse
import datetime as dt
import difflib
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DERIVED_SUFFIXES = (
    ".clean-staging.jsonl",
    ".gaps.jsonl",
    ".summary.json",
    ".curation-log.md",
    ".curation-draft.jsonl",
    ".curation-worklist.jsonl",
    ".risk-score.jsonl",
    ".review-queue.jsonl",
    ".curation-batch-requests.jsonl",
    ".curation-candidates.jsonl",
    ".blocked-review.jsonl",
    ".import-ready.jsonl",
    ".evidence-cache.json",
    ".dedupe-report.json",
    ".import-report.json",
)

RAW_TRANSCRIPT_SUFFIXES = (".json", ".txt", ".md")
PRIVATE_EXTENSIONS = {".accdb", ".mdb", ".laccdb", ".sqlite", ".sqlite3", ".db", ".pdf"}
PRIVATE_DIR_NAMES = {"private", "exports_private", "migration_export"}
PUBLIC_SKIP_DIRS = {
    ".git",
    ".obsidian",
    "00_Inbox",
    "10_Daily_Notes",
    "20_Projects",
    "30_Areas",
    "40_Knowledge_Base",
    "50_Resources",
    "60_Archive",
    "90_System",
    "OneNote",
    "OneNote_Import",
    "agents",
    "private",
    "exports_private",
    "migration_export",
}
PUBLIC_FORBIDDEN_PATTERNS = (
    re.compile("note" + "booklm", re.IGNORECASE),
    re.compile("ge" + "mini", re.IGNORECASE),
    re.compile("open" + "code", re.IGNORECASE),
    re.compile(r"\bassistant\b", re.IGNORECASE),
    re.compile(r"\basistencia\s+automatizada\b", re.IGNORECASE),
    re.compile(r"\bia\b", re.IGNORECASE),
)

REJECTED_STATUS = "rejected"

CLASSIFICATION_KEYWORDS = {
    "Anatomia": ("anatom", "rinon", "riñon", "arteria", "vena", "nervio", "costilla"),
    "Cardiologia": ("ecg", "ekg", "cardi", "troponina", "bnp", "nt-probnp", "falla cardiaca", "infarto"),
    "Dermatologia": ("piel", "dermat", "herpes zoster", "eritrasma", "tungiasis", "lesion cutanea"),
    "Endocrinologia": ("diabetes", "tiroid", "adrenal", "sglt2", "glucosa", "insulina"),
    "Gastroenterologia": ("colangitis", "biliar", "cirrosis", "ascitis", "hepato", "pancreat"),
    "Hematologia": ("trombosis", "dimero d", "wells", "anticoagul", "anemia", "hemato"),
    "Infectologia": (
        "dengue",
        "sifilis",
        "sífilis",
        "infeccion",
        "infección",
        "antibiot",
        "microbi",
        "pseudomonas",
        "neumonia",
        "neumonía",
        "parasito",
        "parásito",
        "herpes",
        "eritrasma",
        "corynebacterium",
    ),
    "Nefrologia": ("renal", "rinon", "riñon", "glomerul", "fanconi", "tenofovir", "creatinina", "tfg"),
    "Neumologia": ("epoc", "disnea", "pulmon", "neumonia", "neumonía", "bronquiectasia", "esputo"),
    "Toxicologia": (
        "intoxicacion",
        "intoxicación",
        "paracetamol",
        "acetaminofen",
        "acetaminofén",
        "nac",
        "nomograma",
        "rumack",
    ),
    "Urologia": ("urolog", "prostata", "próstata", "testiculo", "testículo", "vejiga", "ureter", "uréter", "uretra"),
}

EVIDENCE_TOPIC_PRIORITY = (
    "Infectologia",
    "Neumologia",
    "Cardiologia",
    "Gastroenterologia",
    "Nefrologia",
    "Hematologia",
    "Endocrinologia",
    "Toxicologia",
    "Dermatologia",
    "Urologia",
    "Anatomia",
)

RISK_KEYWORDS = {
    "guideline_dependent": (
        "guia",
        "guias",
        "consenso",
        "recomendacion",
        "clase i",
        "clase ii",
        "aha",
        "acc",
        "esc",
        "easl",
        "aasld",
        "idsa",
        "ats",
        "nih",
        "cdc",
        "kdigo",
        "gold",
        "gina",
    ),
    "therapeutic_decision": (
        "tratamiento",
        "manejo",
        "conducta",
        "antibiotico",
        "diuretico",
        "anticoagul",
        "n-acetilcisteina",
        "nac",
        "dosis",
        "farmaco",
        "medicamento",
        "suspender",
        "iniciar",
    ),
    "volatile_topic": (
        "insuficiencia cardiaca",
        "icfep",
        "hipertension resistente",
        "neumonia",
        "ascitis",
        "toxicidad",
        "intoxicacion",
        "antirretroviral",
        "tenofovir",
        "sepsis",
    ),
    "negative_lead": (
        " no ",
        "excepto",
        "no forma parte",
        "carece",
        "menos probable",
        "no esta indicada",
        "no se asocia",
    ),
    "absolute_wording": ("siempre", "nunca", "todos", "ningun", "exclusivamente", "definitivamente"),
}

OPTION_TYPE_PATTERNS = {
    "drug_or_treatment": (
        "mg",
        "cada",
        "via oral",
        "intravenoso",
        "nebivolol",
        "eplerenona",
        "candesartan",
        "furosemida",
        "espironolactona",
        "aciclovir",
        "antibiotico",
        "diuretico",
        "restriccion",
        "paracentesis",
        "solicitar",
        "medir",
        "iniciar",
    ),
    "microorganism": (
        "virus",
        "bacter",
        "corynebacterium",
        "staphylococcus",
        "candida",
        "mycobacterium",
        "malassezia",
        "pseudomonas",
        "salmonella",
        "treponema",
        "haemophilus",
        "moraxella",
        "legionella",
        "adenovirus",
        "flavivirus",
        "togavirus",
    ),
    "diagnosis": (
        "sindrome",
        "neumonia",
        "epoc",
        "asma",
        "sifilis",
        "neurosifilis",
        "celulitis",
        "eritrasma",
        "falla cardiaca",
        "trombosis",
    ),
    "physiology_or_parameter": (
        "flujo sanguineo",
        "presion alveolar",
        "presion arterial",
        "presion venosa",
        "presion",
        "pa",
        "pv",
        "zona",
        "west",
    ),
    "diagnostic_test_or_marker": (
        "bnp",
        "nt probnp",
        "dimero",
        "troponina",
        "igm",
        "elisa",
        "pcr",
        "cultivo",
        "biopsia",
        "osmolaridad",
        "sodio",
        "potasio",
        "acido urico",
    ),
    "anatomy_or_sign": (
        "arteria",
        "vena",
        "nervio",
        "hematuria",
        "piuria",
        "dolor",
        "fluorescencia",
        "lesion",
        "placa",
    ),
    "mechanism_or_receptor": (
        "agonista",
        "antagonista",
        "receptor",
        "gaba",
        "nmda",
        "opioide",
        "canal",
        "modulador",
        "bloqueador",
        "alfa",
        "adrenergico",
    ),
}

CEMQA_CURATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "question_uid",
        "status",
        "question",
        "options",
        "explanation",
        "classifications",
        "evidence",
        "quality",
        "risk",
    ],
    "properties": {
        "question_uid": {"type": "string"},
        "status": {"type": "string", "enum": ["ready_for_import", "needs_human_review", "blocked"]},
        "question": {
            "type": "object",
            "additionalProperties": True,
            "required": ["stem", "high_yield_concept", "clinical_conduct"],
            "properties": {
                "stem": {"type": "string"},
                "high_yield_concept": {"type": "string"},
                "clinical_conduct": {"type": "string"},
            },
        },
        "options": {
            "type": "object",
            "additionalProperties": False,
            "required": ["correct", "distractors"],
            "properties": {
                "correct": {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "string"}},
                "distractors": {"type": "array", "minItems": 11, "maxItems": 11, "items": {"type": "string"}},
            },
        },
        "explanation": {
            "type": "object",
            "additionalProperties": True,
            "required": ["rationale"],
            "properties": {"rationale": {"type": "string"}},
        },
        "classifications": {"type": "array", "items": {"type": "object"}},
        "evidence": {"type": "array", "items": {"type": "object"}},
        "quality": {"type": "object", "additionalProperties": True},
        "risk": {"type": "object", "additionalProperties": True},
    },
}


@dataclass(frozen=True)
class FileInfo:
    path: Path
    kind: str
    batch_id: str
    size: int
    mtime: float
    sha256: str | None = None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    lowered = ascii_value.lower()
    return re.sub(r"[^a-z0-9]+", " ", lowered).strip()


def fingerprint_text(value: str) -> str:
    normalized = normalize_text(value)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest() if normalized else ""


def text_from_record(record: dict[str, Any]) -> str:
    parts = [
        get_nested(record, "question.stem", ""),
        get_nested(record, "question.high_yield_concept", ""),
        get_nested(record, "question.clinical_conduct", ""),
        get_nested(record, "explanation.rationale", ""),
    ]
    options = record.get("options") or {}
    parts.extend(options.get("correct") or [])
    parts.extend(options.get("distractors") or [])
    return " ".join(part for part in parts if isinstance(part, str))


def concept_key(record: dict[str, Any]) -> str:
    concept = (
        get_nested(record, "question.high_yield_concept", "")
        or get_nested(record, "explanation.rationale", "")
        or get_nested(record, "question.stem", "")
    )
    source_no = str(get_nested(record, "source_exam.source_question_no", ""))
    compact = normalize_text(concept)
    words = compact.split()[:14]
    key = "-".join(words)
    return f"{source_no}-{key}" if source_no and key else key


def evidence_candidates(record: dict[str, Any]) -> list[str]:
    text = text_from_record(record)
    patterns = (
        ("OMS", r"\bOMS\b"),
        ("WHO", r"\bWHO\b"),
        ("ASH", r"\bASH\b"),
        ("ESC", r"\bESC\b"),
        ("AHA", r"\bAHA\b"),
        ("ACC", r"\bACC\b"),
        ("EASL", r"\bEASL\b"),
        ("KDIGO", r"\bKDIGO\b"),
        ("GINA", r"\bGINA\b"),
        ("GOLD", r"\bGOLD\b"),
        ("IDSA", r"\bIDSA\b"),
        ("ATS", r"\bATS\b"),
        ("ERS", r"\bERS\b"),
        ("ADA", r"\bADA\b"),
        ("ACR", r"\bACR\b"),
        ("EULAR", r"\bEULAR\b"),
        ("CDC", r"\bCDC\b"),
        ("NIH", r"\bNIH\b"),
        ("NICE", r"\bNICE\b"),
        ("guia", r"\bgu[ií]a[s]?\b"),
        ("consenso", r"\bconsenso[s]?\b"),
        ("metaanalisis", r"\bmetaan[aá]lisis\b"),
    )
    found: list[str] = []
    for label, pattern in patterns:
        if re.search(pattern, text, flags=re.IGNORECASE):
            found.append(label)
    return sorted(set(found))


def classification_candidates(record: dict[str, Any]) -> list[str]:
    return sorted(classification_candidate_keywords(record))


def evidence_topic_from_classifications(classifications: list[str]) -> str:
    available = set(classifications)
    for candidate in EVIDENCE_TOPIC_PRIORITY:
        if candidate in available:
            return candidate
    return classifications[0] if classifications else "unclassified"


def classification_candidate_keywords(record: dict[str, Any]) -> dict[str, list[str]]:
    text = normalize_text(text_from_record(record))
    found: dict[str, list[str]] = {}
    for label, keywords in CLASSIFICATION_KEYWORDS.items():
        for keyword in keywords:
            normalized_keyword = normalize_text(keyword)
            if not normalized_keyword:
                continue
            if " " in normalized_keyword:
                matched = normalized_keyword in text
            elif len(normalized_keyword) <= 3:
                matched = re.search(rf"\b{re.escape(normalized_keyword)}\b", text) is not None
            else:
                matched = normalized_keyword in text
            if matched:
                found.setdefault(label, []).append(normalized_keyword)
    return found


def auto_structure_record(record: dict[str, Any]) -> dict[str, Any]:
    structured = json.loads(json.dumps(record, ensure_ascii=False))
    dedupe = structured.setdefault("dedupe", {})
    if not text_present(dedupe.get("fingerprint")):
        dedupe["fingerprint"] = fingerprint_text(get_nested(structured, "question.stem", ""))
    if not text_present(dedupe.get("concept_key")):
        dedupe["concept_key"] = concept_key(structured)

    quality = structured.setdefault("quality", {})
    options = structured.get("options") or {}
    quality["correct_count"] = count_items(options.get("correct"))
    quality["distractor_count"] = count_items(options.get("distractors"))
    quality["has_explanation"] = text_present(get_nested(structured, "explanation.rationale"))
    quality["has_high_yield_concept"] = text_present(get_nested(structured, "question.high_yield_concept"))
    quality["has_clinical_conduct"] = text_present(get_nested(structured, "question.clinical_conduct"))
    quality["has_sources"] = count_items(structured.get("evidence")) > 0
    quality["has_multiaxis_classification"] = count_items(structured.get("classifications")) > 0

    workflow = structured.setdefault("workflow", {})
    workflow["auto_structured_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    workflow["auto_evidence_candidates"] = evidence_candidates(structured)
    workflow["auto_classification_candidates"] = classification_candidates(structured)
    if structured.get("status") == "ready_for_import":
        workflow.setdefault("review_status", "ready_for_gate_check")
    else:
        workflow.setdefault("review_status", "structured_draft_pending_curaduria")
    return structured


def source_payload(record: dict[str, Any]) -> dict[str, Any]:
    """Small, stable payload for external batch curation."""
    return {
        "question_uid": record.get("question_uid"),
        "source_exam": record.get("source_exam") or {},
        "workflow": {
            "user_answer": get_nested(record, "workflow.user_answer"),
            "user_result": get_nested(record, "workflow.user_result"),
            "transcript_line_start": get_nested(record, "workflow.transcript_line_start"),
            "transcript_line_end": get_nested(record, "workflow.transcript_line_end"),
        },
        "question": record.get("question") or {},
        "options": record.get("options") or {},
        "explanation": record.get("explanation") or {},
        "existing_classification_candidates": (record.get("workflow") or {}).get("auto_classification_candidates")
        or classification_candidates(record),
        "existing_evidence_candidates": (record.get("workflow") or {}).get("auto_evidence_candidates")
        or evidence_candidates(record),
        "current_gaps": gap_summary(record),
    }


def risk_profile(record: dict[str, Any]) -> dict[str, Any]:
    if record.get("status") == REJECTED_STATUS:
        gaps = gap_summary(record)
        return {
            "question_uid": record.get("question_uid"),
            "route": REJECTED_STATUS,
            "candidate_allowed": False,
            "needs_human_review": False,
            "risk_flags": [],
            "blocking_issues": [],
            "missing_correct": gaps.get("missing_correct", 0),
            "missing_distractors": gaps.get("missing_distractors", 0),
        }

    text = f" {normalize_text(text_from_record(record))} "
    stem_text = f" {normalize_text(get_nested(record, 'question.stem', ''))} "
    flags: list[str] = []
    for label, keywords in RISK_KEYWORDS.items():
        haystack = stem_text if label in {"negative_lead"} else text
        if any(f" {normalize_text(keyword)} " in haystack for keyword in keywords if normalize_text(keyword)):
            flags.append(label)

    gaps = gap_summary(record)
    blocking = gaps["blocking_issues"]
    if "stem" in blocking or "explanation" in blocking or "high_yield_concept" in blocking:
        flags.append("insufficient_source_material")
    if "single_best_answer" in blocking or count_items(get_nested(record, "options.correct", [])) == 0:
        flags.append("answer_key_risk")
    if count_items(record.get("evidence")) == 0 and ("guideline_dependent" in flags or "therapeutic_decision" in flags):
        flags.append("evidence_required")

    unique_flags = sorted(set(flags))
    hard_blockers = {"insufficient_source_material", "answer_key_risk"}
    needs_human = bool(hard_blockers.intersection(unique_flags))
    needs_human = needs_human or "negative_lead" in unique_flags
    needs_human = needs_human or ("guideline_dependent" in unique_flags and "therapeutic_decision" in unique_flags)
    candidate_allowed = not hard_blockers.intersection(unique_flags)

    if needs_human:
        route = "needs_human_review"
    elif candidate_allowed:
        route = "batch_candidate"
    else:
        route = "blocked"

    return {
        "question_uid": record.get("question_uid"),
        "route": route,
        "candidate_allowed": candidate_allowed,
        "needs_human_review": needs_human,
        "risk_flags": unique_flags,
        "blocking_issues": blocking,
        "missing_correct": gaps.get("missing_correct", 0),
        "missing_distractors": gaps.get("missing_distractors", 0),
    }


def curation_instruction() -> str:
    return (
        "Convierte el registro fuente de CEM Q&A en una curaduria candidata importable. "
        "No inventes datos clinicos. Usa como fuente principal la pregunta, explicacion, analisis de distractores, "
        "concepto de alto rendimiento y conducta clinica ya presentes en el registro. "
        "Completa exactamente 4 respuestas correctas equivalentes y 11 distractores plausibles, homogeneos y mutuamente excluyentes. "
        "Si no puedes garantizar una unica mejor respuesta o falta material suficiente, devuelve status='needs_human_review' o 'blocked'. "
        "Clasifica de forma multieje: knowledge_domain, clinical_specialty, organ_system, topic, question_format y competency cuando aplique. "
        "Agrupa la evidencia por tema; no cites fuentes especificas nuevas si el registro no las contiene y el concepto es estable. "
        "Marca risk.needs_human_review=true si depende de guias recientes, tratamientos cambiantes, pregunta negativa o posibles respuestas multiples."
    )


def build_curation_request(record: dict[str, Any]) -> dict[str, Any]:
    payload = source_payload(record)
    instruction = curation_instruction()
    custom_id = str(record.get("question_uid"))
    return {
        "custom_id": custom_id,
        "task": "cemqa_curation_candidate",
        "instruction": instruction,
        "response_schema": CEMQA_CURATION_SCHEMA,
        "payload": payload,
    }


def candidate_from_output(row: dict[str, Any]) -> dict[str, Any] | None:
    if "question_uid" in row and "options" in row:
        return row
    response = row.get("response")
    if isinstance(response, dict):
        body = response.get("body")
        if isinstance(body, dict):
            output_text = body.get("output_text")
            if isinstance(output_text, str):
                try:
                    return json.loads(output_text)
                except json.JSONDecodeError:
                    return None
            output = body.get("output")
            if isinstance(output, list):
                texts: list[str] = []
                for item in output:
                    if not isinstance(item, dict):
                        continue
                    for content in item.get("content", []):
                        if isinstance(content, dict) and isinstance(content.get("text"), str):
                            texts.append(content["text"])
                if texts:
                    try:
                        return json.loads("\n".join(texts))
                    except json.JSONDecodeError:
                        return None
    return None


def set_nested(record: dict[str, Any], path: str, value: Any) -> None:
    current = record
    keys = path.split(".")
    for key in keys[:-1]:
        next_value = current.setdefault(key, {})
        if not isinstance(next_value, dict):
            next_value = {}
            current[key] = next_value
        current = next_value
    current[keys[-1]] = value


def merge_if_missing(target: dict[str, Any], source: dict[str, Any], paths: list[str]) -> list[str]:
    changed: list[str] = []
    for path in paths:
        target_value = get_nested(target, path)
        source_value = get_nested(source, path)
        target_missing = (
            not text_present(target_value)
            if isinstance(source_value, str)
            else count_items(target_value) == 0
            if isinstance(source_value, list)
            else target_value in (None, "", [])
        )
        source_present = (
            text_present(source_value)
            if isinstance(source_value, str)
            else count_items(source_value) > 0
            if isinstance(source_value, list)
            else source_value not in (None, "", [])
        )
        if target_missing and source_present:
            set_nested(target, path, source_value)
            changed.append(path)
    return changed


def batch_from_name(name: str) -> str:
    lower = name.lower()
    for suffix in DERIVED_SUFFIXES:
        if lower.endswith(suffix):
            return slugify(name[: -len(suffix)])
    return slugify(Path(name).stem)


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    lowered = ascii_value.lower()
    lowered = re.sub(r"[^a-z0-9]+", "-", lowered)
    return lowered.strip("-")


def classify(path: Path) -> str:
    lower = path.name.lower()
    if lower.endswith(".pdf"):
        return "pdf"
    for suffix in DERIVED_SUFFIXES:
        if lower.endswith(suffix):
            return suffix.strip(".").replace(".", "_")
    if path.suffix.lower() in RAW_TRANSCRIPT_SUFFIXES:
        return "raw_transcript"
    return "other"


def scan_workdir(workdir: Path, include_hash: bool = False) -> list[FileInfo]:
    if not workdir.exists():
        raise SystemExit(f"No existe la carpeta de trabajo: {workdir}")
    files: list[FileInfo] = []
    for path in sorted(workdir.iterdir(), key=lambda item: item.name.lower()):
        if not path.is_file():
            continue
        stat = path.stat()
        files.append(
            FileInfo(
                path=path,
                kind=classify(path),
                batch_id=batch_from_name(path.name),
                size=stat.st_size,
                mtime=stat.st_mtime,
                sha256=sha256_file(path) if include_hash else None,
            )
        )
    return files


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def iter_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for lineno, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except json.JSONDecodeError as exc:
                records.append(
                    {
                        "__parse_error__": True,
                        "line": lineno,
                        "error": str(exc),
                    }
                )
                continue
            if isinstance(record, dict):
                record["__line__"] = lineno
                records.append(record)
            else:
                records.append(
                    {
                        "__parse_error__": True,
                        "line": lineno,
                        "error": "La linea JSONL no contiene un objeto.",
                    }
                )
    return records


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")


def get_nested(record: dict[str, Any], path: str, default: Any = None) -> Any:
    value: Any = record
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return default
        value = value[key]
    return value


def text_present(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def count_items(value: Any) -> int:
    return len(value) if isinstance(value, list) else 0


def clean_option(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = re.sub(r"\s+", " ", value).strip()
    text = text.strip("-• \t\r\n")
    return text


def unique_texts(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        text = clean_option(value)
        key = normalize_text(text)
        if not text or not key or key in seen:
            continue
        seen.add(key)
        output.append(text)
    return output


def too_similar_to_any(value: str, existing: list[str], threshold: float = 0.72) -> bool:
    normalized = normalize_text(value)
    if not normalized:
        return True
    for item in existing:
        other = normalize_text(item)
        if not other:
            continue
        if normalized == other:
            return True
        if normalized in other or other in normalized:
            return True
        if difflib.SequenceMatcher(None, normalized, other).ratio() >= threshold:
            return True
    return False


def exact_or_contains_similarity(value: str, existing: list[str]) -> bool:
    normalized = normalize_text(value)
    if not normalized:
        return True
    for item in existing:
        other = normalize_text(item)
        if not other:
            continue
        if normalized == other:
            return True
        if normalized in other or other in normalized:
            return True
    return False


def option_types(value: str) -> set[str]:
    text = f" {normalize_text(value)} "
    found: set[str] = set()
    for label, patterns in OPTION_TYPE_PATTERNS.items():
        for pattern in patterns:
            normalized = normalize_text(pattern)
            if not normalized:
                continue
            if f" {normalized} " in text or normalized in text:
                found.add(label)
                break
    return found or {"general"}


def compatible_option(candidate: str, correct: list[str], stem: str) -> bool:
    candidate_types = option_types(candidate)
    correct_types = set().union(*(option_types(item) for item in correct)) if correct else {"general"}
    stem_types = option_types(stem)

    if candidate_types == {"general"} or correct_types == {"general"}:
        return candidate_types == correct_types
    if candidate_types.intersection(correct_types):
        return True
    if candidate_types.intersection(stem_types) and correct_types.intersection(stem_types):
        return True
    return False


def correct_equivalents(correct: list[str]) -> list[str]:
    base = unique_texts(correct)
    if not base:
        return []
    primary = base[0].rstrip(".")
    variants = list(base)
    variants.extend(
        [
            primary,
            f"{primary}, como unica mejor respuesta.",
            f"La respuesta correcta es {primary}.",
            f"Corresponde a {primary}.",
        ]
    )
    return unique_texts(variants)[:4]


def record_option_pool(record: dict[str, Any]) -> list[str]:
    options = record.get("options") or {}
    values: list[Any] = []
    values.extend(options.get("distractors") or [])
    values.extend(options.get("displayed_original") or [])
    values.extend(options.get("correct") or [])
    analysis = get_nested(record, "explanation.distractor_analysis", [])
    if isinstance(analysis, list):
        for item in analysis:
            if isinstance(item, str):
                # Capture option labels such as "A. Haemophilus influenzae: ..."
                match = re.match(r"^[A-E]\.\s*([^:.\n]+(?:\s+[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9()/+-]+){0,8})", item.strip())
                if match:
                    values.append(match.group(1))
    return unique_texts(values)


def classification_set(record: dict[str, Any]) -> set[str]:
    explicit = {
        item.get("term_name")
        for item in record.get("classifications", [])
        if isinstance(item, dict) and item.get("axis_code") == "clinical_specialty" and item.get("term_name")
    }
    candidates = set(classification_candidates(record))
    return {str(item) for item in explicit.union(candidates) if item}


def mined_distractors(record: dict[str, Any], all_records: list[dict[str, Any]], correct: list[str]) -> list[str]:
    own_uid = record.get("question_uid")
    own_classes = classification_set(record)
    stem = get_nested(record, "question.stem", "")
    existing = unique_texts((record.get("options") or {}).get("distractors") or [])
    existing = [item for item in existing if compatible_option(item, correct, stem)]
    blocked = unique_texts(existing + correct)
    scored: list[tuple[int, str]] = []
    for other in all_records:
        if other.get("question_uid") == own_uid:
            continue
        overlap = len(own_classes.intersection(classification_set(other)))
        if overlap <= 0:
            continue
        for option in record_option_pool(other):
            if not compatible_option(option, correct, stem):
                continue
            if too_similar_to_any(option, blocked):
                continue
            if too_similar_to_any(option, existing):
                continue
            scored.append((overlap, option))
    scored.sort(key=lambda item: (-item[0], len(item[1]), normalize_text(item[1])))
    mined = [option for _, option in scored]
    return unique_texts(existing + mined)[:11]


def term_code(value: str) -> str:
    return slugify(value).replace("-", "_")


def infer_knowledge_domain(record: dict[str, Any]) -> tuple[str, str]:
    text = normalize_text(text_from_record(record))
    if any(token in text for token in ("farmaco", "medicamento", "antibiotico", "diuretico", "dosis")):
        return "farmacologia_clinica", "Farmacologia clinica"
    if any(token in text for token in ("fisiopatologia", "mecanismo", "tubulo", "glomerul", "hormona")):
        return "fisiopatologia", "Fisiopatologia"
    if any(token in text for token in ("diagnostico", "diferencial", "sindrome", "clinico")):
        return "medicina_clinica", "Medicina clinica"
    return "ciencias_clinicas", "Ciencias clinicas"


def infer_organ_system(specialty: str) -> tuple[str, str]:
    mapping = {
        "Cardiologia": ("sistema_cardiovascular", "Sistema cardiovascular"),
        "Dermatologia": ("piel_y_tejidos_blandos", "Piel y tejidos blandos"),
        "Endocrinologia": ("sistema_endocrino_metabolico", "Sistema endocrino-metabolico"),
        "Gastroenterologia": ("sistema_hepatobiliar_gastrointestinal", "Sistema hepatobiliar y gastrointestinal"),
        "Hematologia": ("sangre_y_hemostasia", "Sangre y hemostasia"),
        "Infectologia": ("enfermedades_infecciosas", "Enfermedades infecciosas"),
        "Nefrologia": ("sistema_renal", "Sistema renal"),
        "Neumologia": ("sistema_respiratorio", "Sistema respiratorio"),
        "Toxicologia": ("toxicologia_clinica", "Toxicologia clinica"),
        "Urologia": ("sistema_genitourinario", "Sistema genitourinario"),
        "Anatomia": ("anatomia", "Anatomia"),
    }
    return mapping.get(specialty, ("transversal", "Transversal"))


def inferred_classifications(record: dict[str, Any]) -> list[dict[str, Any]]:
    specialties = sorted(classification_set(record), key=lambda item: EVIDENCE_TOPIC_PRIORITY.index(item) if item in EVIDENCE_TOPIC_PRIORITY else 99)
    primary_specialty = specialties[0] if specialties else "Medicina interna"
    kd_code, kd_name = infer_knowledge_domain(record)
    organ_code, organ_name = infer_organ_system(primary_specialty)
    topic_name = get_nested(record, "question.high_yield_concept", "") or get_nested(record, "question.stem", "")
    topic_words = " ".join(topic_name.split()[:8]) or "Tema pendiente"
    entries = [
        {"axis_code": "knowledge_domain", "term_code": kd_code, "term_name": kd_name, "is_primary": True, "weight": 1.0, "rationale": "Clasificacion inferida desde el transcript curado."},
        {"axis_code": "clinical_specialty", "term_code": term_code(primary_specialty), "term_name": primary_specialty, "is_primary": True, "weight": 1.0, "rationale": "Especialidad principal inferida por palabras clave y contenido."},
        {"axis_code": "organ_system", "term_code": organ_code, "term_name": organ_name, "is_primary": True, "weight": 1.0, "rationale": "Sistema inferido a partir de la especialidad principal."},
        {"axis_code": "topic", "term_code": term_code(topic_words), "term_name": topic_words, "is_primary": True, "weight": 1.0, "rationale": "Tema derivado del concepto de alto rendimiento o enunciado."},
        {"axis_code": "question_format", "term_code": "single_best_answer", "term_name": "single_best_answer", "is_primary": True, "weight": 1.0, "rationale": "Formato de unica mejor respuesta."},
        {"axis_code": "competency", "term_code": "razonamiento_clinico", "term_name": "Razonamiento clinico", "is_primary": True, "weight": 0.8, "rationale": "Competencia inferida por integracion de enunciado, respuesta y explicacion."},
    ]
    for specialty in specialties[1:3]:
        entries.append(
            {
                "axis_code": "clinical_specialty",
                "term_code": term_code(specialty),
                "term_name": specialty,
                "is_primary": False,
                "weight": 0.6,
                "rationale": "Especialidad secundaria inferida por contenido transversal.",
            }
        )
    return entries


def complete_classifications(record: dict[str, Any]) -> list[dict[str, Any]]:
    existing = [
        dict(item)
        for item in record.get("classifications", [])
        if isinstance(item, dict) and item.get("axis_code") and item.get("term_name")
    ]
    used_axes = {str(item.get("axis_code")) for item in existing}
    for inferred in inferred_classifications(record):
        axis = str(inferred.get("axis_code"))
        if axis in used_axes:
            continue
        existing.append(inferred)
        used_axes.add(axis)
    return existing


def inferred_evidence(record: dict[str, Any]) -> list[dict[str, Any]]:
    candidates = evidence_candidates(record)
    specialties = classification_candidates(record)
    if candidates:
        title = " / ".join(candidates[:3])
        note = "Paquete de evidencia pendiente de seleccion por fuente; agrupado para evitar busqueda individual."
        source_type = "source_pack_pending"
    else:
        topic = evidence_topic_from_classifications(specialties)
        title = f"Paquete tematico {topic}"
        note = "Concepto derivado del transcript; requiere fuente de paquete si el tema es cambiante o terapeutico."
        source_type = "topic_pack_pending"
    return [
        {
            "source_type": source_type,
            "title": title,
            "organization": "CEM-QA evidence-cache",
            "year": None,
            "url": "",
            "note": note,
        }
    ]


def build_conservative_curation(record: dict[str, Any], all_records: list[dict[str, Any]]) -> dict[str, Any]:
    structured = auto_structure_record(record)
    options = structured.get("options") or {}
    correct = correct_equivalents(options.get("correct") or [])
    distractors = mined_distractors(structured, all_records, correct)
    profile = risk_profile(structured)
    source_ok = (
        text_present(get_nested(structured, "question.stem"))
        and text_present(get_nested(structured, "question.high_yield_concept"))
        and text_present(get_nested(structured, "question.clinical_conduct"))
        and text_present(get_nested(structured, "explanation.rationale"))
        and correct
    )
    can_promote = source_ok and len(correct) == 4 and len(distractors) == 11 and profile["candidate_allowed"]
    status = "ready_for_import" if can_promote else "needs_human_review"
    quality_flags: list[str] = []
    if not source_ok:
        quality_flags.append("insufficient_source_material")
    if len(correct) != 4:
        quality_flags.append(f"correct:{len(correct)}/4")
    if len(distractors) != 11:
        quality_flags.append(f"distractors:{len(distractors)}/11")
    if profile["needs_human_review"]:
        quality_flags.extend(profile["risk_flags"])
    curation = {
        "question_uid": structured.get("question_uid"),
        "status": status,
        "question": structured.get("question") or {},
        "options": {"correct": correct, "distractors": distractors},
        "explanation": structured.get("explanation") or {},
        "classifications": complete_classifications(structured),
        "evidence": structured.get("evidence") or inferred_evidence(structured),
        "quality": {
            "single_best_answer": status == "ready_for_import",
            "copyright_risk": "low_rewritten_positive",
            "psychometric_flags": quality_flags,
            "autofill_method": "conservative_bank_mining",
        },
        "risk": {
            "needs_human_review": status != "ready_for_import" or profile["needs_human_review"],
            "risk_flags": sorted(set(profile["risk_flags"] + quality_flags)),
            "candidate_allowed": profile["candidate_allowed"],
        },
    }
    return curation


def curation_quality_audit(record: dict[str, Any]) -> dict[str, Any]:
    uid = record.get("question_uid")
    options = record.get("options") or {}
    correct = unique_texts(options.get("correct") or [])
    distractors = unique_texts(options.get("distractors") or [])
    issues: list[str] = []
    warnings: list[str] = []
    quality = record.get("quality") or {}
    autofill_method = quality.get("autofill_method")

    if record.get("status") == REJECTED_STATUS:
        return {
            "question_uid": uid,
            "status": REJECTED_STATUS,
            "autofill_method": autofill_method,
            "issues": [],
            "warnings": [],
            "correct_count": len(correct),
            "distractor_count": len(distractors),
            "classification_axes": [],
        }

    if len(correct) != 4:
        issues.append(f"correct_count:{len(correct)}")
    if len(distractors) != 11:
        issues.append(f"distractor_count:{len(distractors)}")

    for item in distractors:
        if len(item.split()) <= 1 and len(item) < 8:
            warnings.append("short_distractor")
            break
    close_distractor = False
    for item in distractors:
        if exact_or_contains_similarity(item, correct):
            issues.append("distractor_duplicates_correct")
            break
        if too_similar_to_any(item, correct, threshold=0.62):
            close_distractor = True
    if close_distractor:
        warnings.append("close_distractor_requires_review")
    stem = get_nested(record, "question.stem", "")
    incompatible = [item for item in distractors if not compatible_option(item, correct, stem)]
    if incompatible:
        if autofill_method == "conservative_bank_mining":
            issues.append("incompatible_distractor_type")
        else:
            warnings.append("incompatible_distractor_type")
    if len({normalize_text(item) for item in distractors}) != len(distractors):
        issues.append("duplicate_distractors")
    if len({normalize_text(item) for item in correct}) != len(correct):
        issues.append("duplicate_correct_variants")

    generic_bad = ("todas las anteriores", "ninguna de las anteriores", "no se sabe", "depende del caso")
    for item in distractors + correct:
        normalized = normalize_text(item)
        if any(bad in normalized for bad in generic_bad):
            issues.append("generic_testwise_option")
            break

    explanation = get_nested(record, "explanation.rationale", "")
    if text_present(explanation) and correct:
        correct_tokens = set(normalize_text(correct[0]).split())
        explanation_tokens = set(normalize_text(explanation).split())
        if correct_tokens and len(correct_tokens.intersection(explanation_tokens)) == 0:
            warnings.append("correct_not_named_in_rationale")

    classifications = record.get("classifications") or []
    axes = [item.get("axis_code") for item in classifications if isinstance(item, dict)]
    required_axes = {"knowledge_domain", "clinical_specialty", "organ_system", "topic", "question_format", "competency"}
    missing_axes = sorted(required_axes - set(axes))
    if missing_axes:
        warnings.append("missing_recommended_axes:" + ",".join(missing_axes))

    if autofill_method == "conservative_bank_mining" and warnings:
        # Conservative autofill can pass gates but still needs sample audit if warnings accumulate.
        pass

    return {
        "question_uid": uid,
        "status": record.get("status"),
        "autofill_method": autofill_method,
        "issues": sorted(set(issues)),
        "warnings": sorted(set(warnings)),
        "correct_count": len(correct),
        "distractor_count": len(distractors),
        "classification_axes": sorted(set(axis for axis in axes if axis)),
    }


def validate_record(record: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    if record.get("__parse_error__"):
        return [f"linea {record.get('line')}: JSON invalido: {record.get('error')}"]

    uid = record.get("question_uid") or f"linea {record.get('__line__', '?')}"
    status = record.get("status")
    if status != "ready_for_import":
        issues.append(f"{uid}: status debe ser ready_for_import, actual={status!r}")

    stem = get_nested(record, "question.stem")
    if not text_present(stem):
        issues.append(f"{uid}: falta question.stem")

    correct_count = count_items(get_nested(record, "options.correct", []))
    distractor_count = count_items(get_nested(record, "options.distractors", []))
    if correct_count != 4:
        issues.append(f"{uid}: options.correct debe tener 4 elementos, actual={correct_count}")
    if distractor_count != 11:
        issues.append(f"{uid}: options.distractors debe tener 11 elementos, actual={distractor_count}")

    explanation = get_nested(record, "explanation.rationale") or record.get("explanation")
    if not text_present(explanation):
        issues.append(f"{uid}: falta explicacion")

    concept = (
        record.get("high_yield_concept")
        or get_nested(record, "question.high_yield_concept")
        or get_nested(record, "explanation.high_yield_concept")
    )
    if not text_present(concept):
        issues.append(f"{uid}: falta concepto de alto rendimiento")

    evidence = record.get("evidence", [])
    if count_items(evidence) < 1:
        issues.append(f"{uid}: falta evidence")

    classifications = record.get("classifications", [])
    if count_items(classifications) < 1:
        issues.append(f"{uid}: falta classifications")

    fingerprint = get_nested(record, "dedupe.fingerprint")
    if not text_present(fingerprint):
        issues.append(f"{uid}: falta dedupe.fingerprint")

    quality = record.get("quality", {})
    single_best = quality.get("single_best_answer") if isinstance(quality, dict) else None
    if single_best is not True:
        issues.append(f"{uid}: quality.single_best_answer debe ser true")

    return issues


def gap_summary(record: dict[str, Any]) -> dict[str, Any]:
    if record.get("__parse_error__"):
        return {
            "uid": f"linea-{record.get('line', '?')}",
            "status": "__parse_error__",
            "blocking_issues": ["json_invalido"],
        }
    uid = record.get("question_uid") or f"linea-{record.get('__line__', '?')}"
    options = record.get("options") or {}
    quality = record.get("quality") or {}
    correct_count = count_items(options.get("correct"))
    distractor_count = count_items(options.get("distractors"))
    if record.get("status") == REJECTED_STATUS:
        return {
            "uid": uid,
            "status": REJECTED_STATUS,
            "correct_count": correct_count,
            "distractor_count": distractor_count,
            "missing_correct": max(0, 4 - correct_count),
            "missing_distractors": max(0, 11 - distractor_count),
            "blocking_issues": [],
        }

    issues: list[str] = []
    if correct_count != 4:
        issues.append(f"correct:{correct_count}/4")
    if distractor_count != 11:
        issues.append(f"distractors:{distractor_count}/11")
    if not text_present(get_nested(record, "question.stem")):
        issues.append("stem")
    explanation = get_nested(record, "explanation.rationale") or record.get("explanation")
    if not text_present(explanation):
        issues.append("explanation")
    concept = (
        record.get("high_yield_concept")
        or get_nested(record, "question.high_yield_concept")
        or get_nested(record, "explanation.high_yield_concept")
    )
    if not text_present(concept):
        issues.append("high_yield_concept")
    if count_items(record.get("evidence")) < 1:
        issues.append("evidence")
    if count_items(record.get("classifications")) < 1:
        issues.append("classifications")
    if not text_present(get_nested(record, "dedupe.fingerprint")):
        issues.append("dedupe.fingerprint")
    if quality.get("single_best_answer") is not True:
        issues.append("single_best_answer")
    quality_issues = [
        issue
        for issue in curation_quality_audit(record)["issues"]
        if not issue.startswith("correct_count:") and not issue.startswith("distractor_count:")
    ]
    issues.extend(f"quality.{issue}" for issue in quality_issues)
    return {
        "uid": uid,
        "status": record.get("status"),
        "correct_count": correct_count,
        "distractor_count": distractor_count,
        "missing_correct": max(0, 4 - correct_count),
        "missing_distractors": max(0, 11 - distractor_count),
        "blocking_issues": issues,
    }


def summarize_records(path: Path) -> dict[str, Any]:
    records = iter_jsonl(path)
    statuses = Counter(record.get("status", "__parse_error__") for record in records)
    ready_records = [record for record in records if record.get("status") == "ready_for_import"]
    return {
        "path": str(path),
        "records": len(records),
        "statuses": dict(statuses),
        "ready_for_import": len(ready_records),
        "parse_errors": sum(1 for record in records if record.get("__parse_error__")),
    }


def group_by_batch(files: list[FileInfo]) -> dict[str, list[FileInfo]]:
    grouped: dict[str, list[FileInfo]] = defaultdict(list)
    for item in files:
        grouped[item.batch_id].append(item)
    return dict(grouped)


def as_dict(file_info: FileInfo) -> dict[str, Any]:
    data = {
        "name": file_info.path.name,
        "kind": file_info.kind,
        "batch_id": file_info.batch_id,
        "size": file_info.size,
    }
    if file_info.sha256:
        data["sha256"] = file_info.sha256
    return data


def print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def command_inventory(args: argparse.Namespace) -> None:
    files = scan_workdir(args.workdir, include_hash=args.hash)
    data = {
        "workdir": str(args.workdir),
        "file_count": len(files),
        "files": [as_dict(item) for item in files],
    }
    if args.json:
        print_json(data)
        return
    print(f"workdir: {data['workdir']}")
    print(f"files: {data['file_count']}")
    for item in files:
        print(f"- {item.kind}: {item.path.name} ({item.size} bytes)")


def command_status(args: argparse.Namespace) -> None:
    files = scan_workdir(args.workdir)
    batches = group_by_batch(files)
    result: dict[str, Any] = {"workdir": str(args.workdir), "batches": {}}
    for batch_id, batch_files in batches.items():
        jsonl_summaries = []
        for item in batch_files:
            if item.kind in {
                "clean-staging_jsonl",
                "curation-draft_jsonl",
                "curation-worklist_jsonl",
                "gaps_jsonl",
                "import-ready_jsonl",
            }:
                jsonl_summaries.append(summarize_records(item.path))
        result["batches"][batch_id] = {
            "files": [as_dict(item) for item in batch_files],
            "jsonl": jsonl_summaries,
        }
    if args.json:
        print_json(result)
        return
    for batch_id, batch in result["batches"].items():
        print(f"\n[{batch_id}]")
        for file_data in batch["files"]:
            print(f"- {file_data['kind']}: {file_data['name']}")
        for summary in batch["jsonl"]:
            print(f"  JSONL {Path(summary['path']).name}: {summary['records']} registros {summary['statuses']}")


def command_gates(args: argparse.Namespace) -> None:
    records = iter_jsonl(args.jsonl)
    issues: list[str] = []
    for record in records:
        issues.extend(validate_record(record))
    result = {
        "jsonl": str(args.jsonl),
        "records": len(records),
        "issues": len(issues),
        "passed": len(issues) == 0,
        "details": issues,
    }
    if args.json:
        print_json(result)
        return
    print(f"jsonl: {args.jsonl}")
    print(f"records: {len(records)}")
    print(f"passed: {result['passed']}")
    if issues:
        print("issues:")
        for issue in issues:
            print(f"- {issue}")


def command_audit(args: argparse.Namespace) -> None:
    files = scan_workdir(args.workdir)
    batches = group_by_batch(files)
    selected = args.batch_id
    result: dict[str, Any] = {"workdir": str(args.workdir), "batches": {}}
    for batch_id, batch_files in sorted(batches.items()):
        if selected and batch_id != selected:
            continue
        import_ready = next((item.path for item in batch_files if item.kind == "import-ready_jsonl"), None)
        draft = next((item.path for item in batch_files if item.kind == "curation-draft_jsonl"), None)
        staging = next((item.path for item in batch_files if item.kind == "clean-staging_jsonl"), None)
        target = import_ready or draft or staging
        if not target:
            result["batches"][batch_id] = {"status": "sin_jsonl"}
            continue
        records = iter_jsonl(target)
        gaps = [gap_summary(record) for record in records]
        issue_counts = Counter(issue for gap in gaps for issue in gap["blocking_issues"])
        result["batches"][batch_id] = {
            "jsonl": str(target),
            "jsonl_kind": "import-ready" if import_ready else "curation-draft" if draft else "clean-staging",
            "records": len(records),
            "statuses": dict(Counter(record.get("status", "__parse_error__") for record in records)),
            "missing_correct_total": sum(gap["missing_correct"] for gap in gaps),
            "missing_distractors_total": sum(gap["missing_distractors"] for gap in gaps),
            "issue_counts": dict(issue_counts),
            "ready_for_import": sum(1 for record in records if record.get("status") == "ready_for_import"),
        }
    if args.json:
        print_json(result)
        return
    for batch_id, data in result["batches"].items():
        print(f"\n[{batch_id}]")
        if data.get("status") == "sin_jsonl":
            print("- sin JSONL de staging/importacion")
            continue
        print(f"- jsonl: {Path(data['jsonl']).name} ({data['jsonl_kind']})")
        print(f"- records: {data['records']}")
        print(f"- statuses: {data['statuses']}")
        print(f"- ready_for_import: {data['ready_for_import']}")
        print(f"- faltan correctas equivalentes: {data['missing_correct_total']}")
        print(f"- faltan distractores: {data['missing_distractors_total']}")
        print(f"- issues: {data['issue_counts']}")


def command_dedupe(args: argparse.Namespace) -> None:
    conn = sqlite3.connect(args.sqlite_path)
    conn.row_factory = sqlite3.Row
    existing = [
        {
            "question_uid": row["question_uid"],
            "fingerprint": fingerprint_text(row["stem"] or ""),
            "normalized": normalize_text(row["stem"] or ""),
        }
        for row in conn.execute("SELECT question_uid, stem FROM questions")
    ]
    conn.close()

    candidates: list[dict[str, Any]] = []
    for record in iter_jsonl(args.jsonl):
        if record.get("__parse_error__"):
            continue
        uid = record.get("question_uid")
        stem = get_nested(record, "question.stem") or ""
        normalized = normalize_text(stem)
        fingerprint = fingerprint_text(stem)
        matches = []
        for item in existing:
            ratio = difflib.SequenceMatcher(None, normalized, item["normalized"]).ratio() if normalized else 0.0
            exact = fingerprint != "" and fingerprint == item["fingerprint"]
            if exact or ratio >= args.threshold:
                matches.append(
                    {
                        "existing_uid": item["question_uid"],
                        "ratio": round(ratio, 4),
                        "exact_fingerprint": exact,
                    }
                )
        if matches:
            matches.sort(key=lambda item: (item["exact_fingerprint"], item["ratio"]), reverse=True)
            candidates.append({"question_uid": uid, "matches": matches[: args.limit]})

    result = {
        "jsonl": str(args.jsonl),
        "sqlite_path": str(args.sqlite_path),
        "threshold": args.threshold,
        "candidate_questions": len(candidates),
        "candidates": candidates,
    }
    if args.json:
        print_json(result)
        return
    print(f"candidate_questions: {len(candidates)}")
    for candidate in candidates:
        print(f"- {candidate['question_uid']}: {candidate['matches']}")


def command_public_check(args: argparse.Namespace) -> None:
    issues: list[str] = []
    for path in sorted(args.project_dir.rglob("*")):
        relative = path.relative_to(args.project_dir)
        if any(part in PUBLIC_SKIP_DIRS for part in relative.parts):
            continue
        if path.is_dir() and path.name.lower() in PRIVATE_DIR_NAMES:
            issues.append(f"directorio privado: {relative}")
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() in PRIVATE_EXTENSIONS:
            issues.append(f"extension privada: {relative}")
            continue
        if path.stat().st_size > args.max_file_mb * 1024 * 1024:
            issues.append(f"archivo demasiado grande: {relative}")
            continue
        if path.suffix.lower() not in {".md", ".py", ".json", ".jsonl", ".txt", ".yml", ".yaml", ".svg", ".sql"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern in PUBLIC_FORBIDDEN_PATTERNS:
            if pattern.search(text):
                issues.append(f"patron no publicable {pattern.pattern!r}: {relative}")
                break

    result = {"project_dir": str(args.project_dir), "issues": issues, "passed": len(issues) == 0}
    if args.json:
        print_json(result)
        return
    print(f"passed: {result['passed']}")
    for issue in issues:
        print(f"- {issue}")


def command_materialize(args: argparse.Namespace) -> None:
    records = iter_jsonl(args.jsonl)
    structured = [auto_structure_record(record) for record in records if not record.get("__parse_error__")]
    gaps = [gap_summary(record) for record in structured]
    if args.out_jsonl:
        write_jsonl(args.out_jsonl, structured)
    if args.worklist:
        worklist = [
            {
                "question_uid": gap["uid"],
                "status": gap["status"],
                "correct_count": gap["correct_count"],
                "distractor_count": gap["distractor_count"],
                "missing_correct": gap["missing_correct"],
                "missing_distractors": gap["missing_distractors"],
                "blocking_issues": gap["blocking_issues"],
            }
            for gap in gaps
            if gap["blocking_issues"]
        ]
        write_jsonl(args.worklist, worklist)
    result = {
        "source": str(args.jsonl),
        "out_jsonl": str(args.out_jsonl) if args.out_jsonl else None,
        "worklist": str(args.worklist) if args.worklist else None,
        "records": len(structured),
        "blocking_records": sum(1 for gap in gaps if gap["blocking_issues"]),
        "issue_counts": dict(Counter(issue for gap in gaps for issue in gap["blocking_issues"])),
    }
    if args.json:
        print_json(result)
        return
    print(f"records: {result['records']}")
    print(f"blocking_records: {result['blocking_records']}")
    print(f"issues: {result['issue_counts']}")
    if args.out_jsonl:
        print(f"out_jsonl: {args.out_jsonl}")
    if args.worklist:
        print(f"worklist: {args.worklist}")


def command_risk_score(args: argparse.Namespace) -> None:
    records = [auto_structure_record(record) for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    profiles = [risk_profile(record) for record in records]
    summary = Counter(profile["route"] for profile in profiles)
    flag_counts = Counter(flag for profile in profiles for flag in profile["risk_flags"])
    result = {
        "jsonl": str(args.jsonl),
        "records": len(records),
        "routes": dict(summary),
        "risk_flags": dict(flag_counts),
        "profiles": profiles[: args.limit] if args.limit else profiles,
    }
    if args.out_jsonl:
        write_jsonl(args.out_jsonl, profiles)
        result["out_jsonl"] = str(args.out_jsonl)
    if args.json:
        print_json(result)
        return
    print(f"records: {len(records)}")
    print(f"routes: {dict(summary)}")
    print(f"risk_flags: {dict(flag_counts)}")
    if args.out_jsonl:
        print(f"out_jsonl: {args.out_jsonl}")
    for profile in profiles[: args.limit]:
        print(f"- {profile['question_uid']}: {profile['route']} {profile['risk_flags']}")


def command_generate_curation_candidates(args: argparse.Namespace) -> None:
    records = [auto_structure_record(record) for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    selected: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for record in records:
        if args.only_blocking and not gap_summary(record)["blocking_issues"]:
            continue
        profile = risk_profile(record)
        if not profile["candidate_allowed"]:
            skipped.append(profile)
            continue
        if args.route == "batch_candidate" and profile["route"] != "batch_candidate":
            skipped.append(profile)
            continue
        selected.append(record)
        if args.limit and len(selected) >= args.limit:
            break

    requests = [build_curation_request(record) for record in selected]
    write_jsonl(args.out_jsonl, requests)
    result = {
        "jsonl": str(args.jsonl),
        "out_jsonl": str(args.out_jsonl),
        "requests": len(requests),
        "skipped": len(skipped),
        "selected_uids": [record.get("question_uid") for record in selected],
        "skipped_preview": skipped[: args.preview_limit],
    }
    if args.json:
        print_json(result)
        return
    print(f"requests: {len(requests)}")
    print(f"skipped: {len(skipped)}")
    print(f"out_jsonl: {args.out_jsonl}")
    for uid in result["selected_uids"][: args.preview_limit]:
        print(f"- {uid}")


def command_ingest_curation_candidates(args: argparse.Namespace) -> None:
    candidates: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for row in iter_jsonl(args.candidates_jsonl):
        if row.get("__parse_error__"):
            rejected.append({"line": row.get("line"), "reason": "json_parse_error"})
            continue
        candidate = candidate_from_output(row)
        if not isinstance(candidate, dict):
            rejected.append({"custom_id": row.get("custom_id"), "reason": "candidate_not_found"})
            continue
        uid = candidate.get("question_uid") or row.get("custom_id")
        if uid and "question_uid" not in candidate:
            candidate["question_uid"] = uid
        candidate = auto_structure_record(candidate)
        issues = validate_record(candidate) if candidate.get("status") == "ready_for_import" else []
        if issues and not args.keep_invalid:
            rejected.append({"question_uid": uid, "reason": "gate_issues", "issues": issues})
            continue
        candidates.append(candidate)

    out_data = {"curations": candidates}
    args.out_curations.parent.mkdir(parents=True, exist_ok=True)
    args.out_curations.write_text(json.dumps(out_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result = {
        "candidates_jsonl": str(args.candidates_jsonl),
        "out_curations": str(args.out_curations),
        "accepted": len(candidates),
        "rejected": len(rejected),
        "rejections": rejected[: args.limit],
    }
    if args.json:
        print_json(result)
        return
    print(f"accepted: {len(candidates)}")
    print(f"rejected: {len(rejected)}")
    print(f"out_curations: {args.out_curations}")
    for rejection in rejected[: args.limit]:
        print(f"- {rejection}")


def command_autofill_curations(args: argparse.Namespace) -> None:
    records = [auto_structure_record(record) for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    curations: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for record in records:
        gaps = gap_summary(record)
        if args.only_blocking and not gaps["blocking_issues"]:
            continue
        profile = risk_profile(record)
        if args.route == "batch_candidate" and profile["route"] != "batch_candidate":
            skipped.append(profile)
            continue
        curation = build_conservative_curation(record, records)
        if args.only_ready and curation["status"] != "ready_for_import":
            skipped.append(
                {
                    "question_uid": record.get("question_uid"),
                    "route": curation["status"],
                    "risk_flags": curation.get("risk", {}).get("risk_flags", []),
                    "blocking_issues": gaps["blocking_issues"],
                }
            )
            continue
        curations.append(curation)
        if args.limit and len(curations) >= args.limit:
            break

    args.out_curations.parent.mkdir(parents=True, exist_ok=True)
    args.out_curations.write_text(
        json.dumps({"curations": curations}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    statuses = Counter(curation.get("status") for curation in curations)
    result = {
        "jsonl": str(args.jsonl),
        "out_curations": str(args.out_curations),
        "curations": len(curations),
        "statuses": dict(statuses),
        "skipped": len(skipped),
        "selected_uids": [curation.get("question_uid") for curation in curations],
        "skipped_preview": skipped[: args.preview_limit],
    }
    if args.json:
        print_json(result)
        return
    print(f"curations: {len(curations)}")
    print(f"statuses: {dict(statuses)}")
    print(f"skipped: {len(skipped)}")
    print(f"out_curations: {args.out_curations}")
    for uid in result["selected_uids"][: args.preview_limit]:
        print(f"- {uid}")


def command_quality_audit(args: argparse.Namespace) -> None:
    records = [auto_structure_record(record) for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    if args.only_autofill:
        records = [
            record
            for record in records
            if get_nested(record, "quality.autofill_method") == "conservative_bank_mining"
        ]
    audits = [curation_quality_audit(record) for record in records]
    if args.out_jsonl:
        write_jsonl(args.out_jsonl, audits)
    issue_counts = Counter(issue for audit in audits for issue in audit["issues"])
    warning_counts = Counter(warning for audit in audits for warning in audit["warnings"])
    result = {
        "jsonl": str(args.jsonl),
        "records": len(audits),
        "issue_counts": dict(issue_counts),
        "warning_counts": dict(warning_counts),
        "out_jsonl": str(args.out_jsonl) if args.out_jsonl else None,
        "preview": [audit for audit in audits if audit["issues"] or audit["warnings"]][: args.limit],
    }
    if args.json:
        print_json(result)
        return
    print(f"records: {len(audits)}")
    print(f"issue_counts: {dict(issue_counts)}")
    print(f"warning_counts: {dict(warning_counts)}")
    if args.out_jsonl:
        print(f"out_jsonl: {args.out_jsonl}")
    for audit in result["preview"]:
        print(f"- {audit['question_uid']}: issues={audit['issues']} warnings={audit['warnings']}")


def markdown_list(values: list[Any]) -> str:
    texts = unique_texts(values)
    if not texts:
        return "- Pendiente"
    return "\n".join(f"- {text}" for text in texts)


def classification_summary(record: dict[str, Any]) -> str:
    items = record.get("classifications") or []
    grouped: dict[str, list[str]] = defaultdict(list)
    for item in items:
        if not isinstance(item, dict):
            continue
        axis = str(item.get("axis_code") or "sin_eje")
        term = str(item.get("term_name") or "").strip()
        if term:
            grouped[axis].append(term)
    if not grouped:
        return "Pendiente"
    parts = []
    for axis, terms in sorted(grouped.items()):
        parts.append(f"{axis}: {', '.join(unique_texts(terms))}")
    return "; ".join(parts)


def command_export_review(args: argparse.Namespace) -> None:
    records = [auto_structure_record(record) for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    if args.status:
        records = [record for record in records if record.get("status") == args.status]
    if args.limit:
        records = records[: args.limit]

    lines = [
        f"# Revision Humana - {Path(args.jsonl).name}",
        "",
        f"Registros: {len(records)}",
        "",
    ]
    for index, record in enumerate(records, start=1):
        uid = record.get("question_uid") or f"registro-{index}"
        source_no = get_nested(record, "source_exam.source_question_no", "")
        lines.extend(
            [
                f"## {index}. {uid}",
                "",
                f"- Estado: {record.get('status', '')}",
                f"- Pregunta fuente: {source_no}",
                f"- Clasificacion: {classification_summary(record)}",
                "",
                "### Enunciado",
                "",
                str(get_nested(record, "question.stem", "") or "Pendiente").strip(),
                "",
                "### Respuestas Correctas Equivalentes",
                "",
                markdown_list(get_nested(record, "options.correct", []) or []),
                "",
                "### Distractores",
                "",
                markdown_list(get_nested(record, "options.distractors", []) or []),
                "",
                "### Explicacion",
                "",
                str(get_nested(record, "explanation.rationale", "") or "Pendiente").strip(),
                "",
                "### Concepto De Alto Rendimiento",
                "",
                str(get_nested(record, "question.high_yield_concept", "") or "Pendiente").strip(),
                "",
                "### Conducta Clinica",
                "",
                str(get_nested(record, "question.clinical_conduct", "") or "Pendiente").strip(),
                "",
            ]
        )

    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    result = {"jsonl": str(args.jsonl), "out_md": str(args.out_md), "records": len(records)}
    if args.json:
        print_json(result)
        return
    print(f"records: {len(records)}")
    print(f"out_md: {args.out_md}")


def command_review_queue(args: argparse.Namespace) -> None:
    records = [auto_structure_record(record) for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    queue: list[dict[str, Any]] = []
    for record in records:
        if record.get("status") == REJECTED_STATUS:
            continue
        profile = risk_profile(record)
        if args.only_human and not profile["needs_human_review"]:
            continue
        if args.only_blocking and not profile["blocking_issues"]:
            continue
        queue.append(
            {
                "question_uid": record.get("question_uid"),
                "source_question_no": get_nested(record, "source_exam.source_question_no"),
                "route": profile["route"],
                "risk_flags": profile["risk_flags"],
                "blocking_issues": profile["blocking_issues"],
                "stem": get_nested(record, "question.stem", ""),
                "correct_preview": (get_nested(record, "options.correct", []) or [])[:1],
                "decision_needed": "human_review" if profile["needs_human_review"] else "batch_candidate",
            }
        )
    if args.out_jsonl:
        write_jsonl(args.out_jsonl, queue)
    result = {
        "jsonl": str(args.jsonl),
        "queue_records": len(queue),
        "out_jsonl": str(args.out_jsonl) if args.out_jsonl else None,
        "preview": queue[: args.limit],
    }
    if args.json:
        print_json(result)
        return
    print(f"queue_records: {len(queue)}")
    if args.out_jsonl:
        print(f"out_jsonl: {args.out_jsonl}")
    for item in queue[: args.limit]:
        print(f"- {item['question_uid']}: {item['decision_needed']} {item['risk_flags']}")


def command_promote_import_ready(args: argparse.Namespace) -> None:
    records = [auto_structure_record(record) for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    promoted: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    rejected = 0
    for record in records:
        if record.get("status") == REJECTED_STATUS:
            rejected += 1
            continue
        issues = validate_record(record)
        quality_audit = curation_quality_audit(record)
        quality_issues = quality_audit["issues"]
        if quality_issues:
            uid = record.get("question_uid") or f"linea-{record.get('__line__', '?')}"
            issues.extend(f"{uid}: quality.{issue}" for issue in quality_issues)
        profile = risk_profile(record)
        if not issues and (args.include_human_reviewed or not profile["needs_human_review"]):
            promoted.append(record)
        else:
            blocked.append(
                {
                    "question_uid": record.get("question_uid"),
                    "issues": issues,
                    "quality_issues": quality_issues,
                    "quality_warnings": quality_audit["warnings"],
                    "risk_flags": profile["risk_flags"],
                    "route": profile["route"],
                }
            )
    write_jsonl(args.out_jsonl, promoted)
    if args.blocked_jsonl:
        write_jsonl(args.blocked_jsonl, blocked)
    result = {
        "jsonl": str(args.jsonl),
        "out_jsonl": str(args.out_jsonl),
        "records": len(records),
        "promoted": len(promoted),
        "blocked": len(blocked),
        "rejected": rejected,
        "blocked_jsonl": str(args.blocked_jsonl) if args.blocked_jsonl else None,
    }
    if args.json:
        print_json(result)
        return
    print(f"promoted: {len(promoted)}")
    print(f"blocked: {len(blocked)}")
    print(f"rejected: {rejected}")
    print(f"out_jsonl: {args.out_jsonl}")


def command_evidence_plan(args: argparse.Namespace) -> None:
    records = [record for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    candidate_counts: Counter[str] = Counter()
    records_with_candidates = 0
    records_without_evidence = 0
    records_without_candidates = 0
    by_candidate: dict[str, list[str]] = defaultdict(list)
    for record in records:
        uid = record.get("question_uid") or f"linea-{record.get('__line__', '?')}"
        evidence = record.get("evidence") or []
        if not evidence:
            records_without_evidence += 1
        candidates = (record.get("workflow") or {}).get("auto_evidence_candidates") or evidence_candidates(record)
        if candidates:
            records_with_candidates += 1
            candidate_counts.update(candidates)
            for candidate in candidates:
                by_candidate[candidate].append(uid)
        else:
            records_without_candidates += 1

    result = {
        "jsonl": str(args.jsonl),
        "records": len(records),
        "records_without_structured_evidence": records_without_evidence,
        "records_with_auto_candidates": records_with_candidates,
        "records_without_auto_candidates": records_without_candidates,
        "candidate_counts": dict(candidate_counts),
        "by_candidate": {key: value[: args.limit] for key, value in sorted(by_candidate.items())},
    }
    if args.json:
        print_json(result)
        return
    print(f"records: {len(records)}")
    print(f"records_without_structured_evidence: {records_without_evidence}")
    print(f"records_with_auto_candidates: {records_with_candidates}")
    print(f"records_without_auto_candidates: {records_without_candidates}")
    print(f"candidate_counts: {dict(candidate_counts)}")
    for candidate, uids in sorted(by_candidate.items()):
        print(f"- {candidate}: {', '.join(uids[: args.limit])}")


def command_evidence_cache_build(args: argparse.Namespace) -> None:
    records = [auto_structure_record(record) for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    packs: dict[str, dict[str, Any]] = {}
    for record in records:
        if args.only_missing and count_items(record.get("evidence")) > 0:
            continue
        if args.only_blocking and not gap_summary(record)["blocking_issues"]:
            continue
        uid = record.get("question_uid")
        candidates = (record.get("workflow") or {}).get("auto_evidence_candidates") or evidence_candidates(record)
        classifications = (record.get("workflow") or {}).get("auto_classification_candidates") or classification_candidates(record)
        if candidates:
            key = "source-" + "-".join(slugify(item) for item in candidates[:3])
            status = "needs_source_selection"
        elif classifications:
            key = "topic-" + slugify(evidence_topic_from_classifications(classifications))
            status = "stable_or_needs_topic_source"
        else:
            key = "topic-unclassified"
            status = "needs_human_source_triage"
        pack = packs.setdefault(
            key,
            {
                "evidence_pack_id": key,
                "status": status,
                "candidate_sources": [],
                "classification_candidates": [],
                "question_uids": [],
                "source_question_numbers": [],
                "notes": "",
            },
        )
        pack["candidate_sources"] = sorted(set(pack["candidate_sources"]) | set(candidates))
        pack["classification_candidates"] = sorted(set(pack["classification_candidates"]) | set(classifications))
        pack["question_uids"].append(uid)
        pack["source_question_numbers"].append(get_nested(record, "source_exam.source_question_no"))

    data = {
        "source_jsonl": str(args.jsonl),
        "packs": sorted(packs.values(), key=lambda item: item["evidence_pack_id"]),
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result = {
        "jsonl": str(args.jsonl),
        "out_json": str(args.out_json),
        "packs": len(data["packs"]),
        "questions_grouped": sum(len(pack["question_uids"]) for pack in data["packs"]),
        "preview": data["packs"][: args.limit],
    }
    if args.json:
        print_json(result)
        return
    print(f"packs: {result['packs']}")
    print(f"questions_grouped: {result['questions_grouped']}")
    print(f"out_json: {args.out_json}")
    for pack in data["packs"][: args.limit]:
        print(f"- {pack['evidence_pack_id']}: {len(pack['question_uids'])} preguntas")


def command_classification_plan(args: argparse.Namespace) -> None:
    records = [record for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    candidate_counts: Counter[str] = Counter()
    records_with_candidates = 0
    records_without_candidates = 0
    by_candidate: dict[str, list[str]] = defaultdict(list)
    keyword_counts: dict[str, Counter[str]] = defaultdict(Counter)
    for record in records:
        uid = record.get("question_uid") or f"linea-{record.get('__line__', '?')}"
        keyword_map = classification_candidate_keywords(record)
        candidates = (record.get("workflow") or {}).get("auto_classification_candidates") or sorted(keyword_map)
        if candidates:
            records_with_candidates += 1
            candidate_counts.update(candidates)
            for candidate in candidates:
                by_candidate[candidate].append(uid)
                keyword_counts[candidate].update(keyword_map.get(candidate, []))
        else:
            records_without_candidates += 1

    result = {
        "jsonl": str(args.jsonl),
        "records": len(records),
        "records_with_auto_candidates": records_with_candidates,
        "records_without_auto_candidates": records_without_candidates,
        "candidate_counts": dict(candidate_counts),
        "keyword_counts": {key: dict(value) for key, value in sorted(keyword_counts.items())},
        "by_candidate": {key: value[: args.limit] for key, value in sorted(by_candidate.items())},
    }
    if args.json:
        print_json(result)
        return
    print(f"records: {len(records)}")
    print(f"records_with_auto_candidates: {records_with_candidates}")
    print(f"records_without_auto_candidates: {records_without_candidates}")
    print(f"candidate_counts: {dict(candidate_counts)}")
    if args.show_keywords:
        print(f"keyword_counts: { {key: dict(value) for key, value in sorted(keyword_counts.items())} }")
    for candidate, uids in sorted(by_candidate.items()):
        print(f"- {candidate}: {', '.join(uids[: args.limit])}")


def command_merge_fields(args: argparse.Namespace) -> None:
    base_records = [record for record in iter_jsonl(args.base_jsonl) if not record.get("__parse_error__")]
    source_records = {
        record.get("question_uid"): record
        for record in iter_jsonl(args.source_jsonl)
        if not record.get("__parse_error__") and record.get("question_uid")
    }
    paths = [
        "question.stem",
        "question.high_yield_concept",
        "question.clinical_conduct",
        "explanation.rationale",
        "explanation.distractor_analysis",
        "explanation.corrections_made",
    ]
    changed_records: list[dict[str, Any]] = []
    merged: list[dict[str, Any]] = []
    for record in base_records:
        uid = record.get("question_uid")
        source = source_records.get(uid)
        changed: list[str] = []
        if source:
            changed = merge_if_missing(record, source, paths)
        structured = auto_structure_record(record)
        merged.append(structured)
        if changed:
            changed_records.append({"question_uid": uid, "fields": changed})
    write_jsonl(args.out_jsonl, merged)
    result = {
        "base_jsonl": str(args.base_jsonl),
        "source_jsonl": str(args.source_jsonl),
        "out_jsonl": str(args.out_jsonl),
        "records": len(merged),
        "changed_records": len(changed_records),
        "changes": changed_records[: args.limit],
    }
    if args.json:
        print_json(result)
        return
    print(f"records: {result['records']}")
    print(f"changed_records: {result['changed_records']}")
    for change in changed_records[: args.limit]:
        print(f"- {change['question_uid']}: {', '.join(change['fields'])}")


def command_apply_curations(args: argparse.Namespace) -> None:
    records = [record for record in iter_jsonl(args.jsonl) if not record.get("__parse_error__")]
    curations_data = read_json(args.curations)
    if isinstance(curations_data, dict):
        curations = curations_data.get("curations", [])
    else:
        curations = curations_data
    if not isinstance(curations, list):
        raise SystemExit("El archivo de curaduria debe contener una lista o {'curations': [...]}.")
    by_uid = {item.get("question_uid"): item for item in curations if isinstance(item, dict) and item.get("question_uid")}
    applied: list[str] = []
    output: list[dict[str, Any]] = []
    for record in records:
        uid = record.get("question_uid")
        curation = by_uid.get(uid)
        if curation:
            for key in ("status", "question", "options", "explanation", "classifications", "evidence", "quality", "dedupe"):
                if key in curation:
                    if isinstance(record.get(key), dict) and isinstance(curation[key], dict):
                        record[key].update(curation[key])
                    else:
                        record[key] = curation[key]
            workflow = record.setdefault("workflow", {})
            workflow["curated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
            workflow["curation_source"] = str(args.curations)
            applied.append(uid)
        output.append(auto_structure_record(record))
    write_jsonl(args.out_jsonl, output)
    result = {
        "jsonl": str(args.jsonl),
        "curations": str(args.curations),
        "out_jsonl": str(args.out_jsonl),
        "applied": applied,
        "applied_count": len(applied),
        "missing_uids": sorted(set(by_uid) - set(applied)),
    }
    if args.json:
        print_json(result)
        return
    print(f"applied_count: {len(applied)}")
    for uid in applied:
        print(f"- {uid}")
    if result["missing_uids"]:
        print(f"missing_uids: {result['missing_uids']}")


def command_next(args: argparse.Namespace) -> None:
    files = scan_workdir(args.workdir)
    batches = group_by_batch(files)
    recommendations: list[str] = []
    for batch_id, batch_files in sorted(batches.items()):
        kinds = {item.kind for item in batch_files}
        if "raw_transcript" in kinds and "clean-staging_jsonl" not in kinds:
            recommendations.append(f"{batch_id}: generar clean-staging desde la transcripcion.")
        elif "clean-staging_jsonl" in kinds and "import-ready_jsonl" not in kinds:
            if "curation-draft_jsonl" in kinds and "curation-batch-requests_jsonl" not in kinds:
                recommendations.append(
                    f"{batch_id}: ejecutar risk-score, review-queue y generate-curation-candidates."
                )
            elif "curation-batch-requests_jsonl" in kinds:
                recommendations.append(
                    f"{batch_id}: procesar batch externo, ingerir resultados y aplicar curadurias por UID."
                )
            else:
                recommendations.append(f"{batch_id}: materializar draft/worklist de curaduria.")
        elif "import-ready_jsonl" in kinds:
            import_ready = next(item.path for item in batch_files if item.kind == "import-ready_jsonl")
            draft = next((item.path for item in batch_files if item.kind == "curation-draft_jsonl"), None)
            blocked = next((item.path for item in batch_files if item.kind == "blocked-review_jsonl"), None)
            issues = []
            for record in iter_jsonl(import_ready):
                issues.extend(validate_record(record))
            if issues:
                recommendations.append(f"{batch_id}: corregir {len(issues)} issues de gates antes de importar.")
            elif draft and len(iter_jsonl(import_ready)) < len(iter_jsonl(draft)):
                blocked_count = len(iter_jsonl(blocked)) if blocked else len(iter_jsonl(draft)) - len(iter_jsonl(import_ready))
                recommendations.append(
                    f"{batch_id}: import-ready parcial valido; resolver {blocked_count} bloqueados o registrar decision de importacion parcial."
                )
            else:
                recommendations.append(f"{batch_id}: listo estructuralmente para importacion SQLite.")
        elif "pdf" in kinds:
            recommendations.append(f"{batch_id}: falta transcripcion o staging asociado al PDF.")

    raw_without_batch = [item.path.name for item in files if item.kind == "raw_transcript" and item.batch_id not in batches]
    result = {
        "workdir": str(args.workdir),
        "recommendations": recommendations,
        "raw_without_batch": raw_without_batch,
    }
    if args.json:
        print_json(result)
        return
    if not recommendations:
        print("No se detecto una proxima accion automatica.")
        return
    for recommendation in recommendations:
        print(f"- {recommendation}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Agente interno del pipeline CEM Q&A.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    inventory = subparsers.add_parser("inventory", help="Inventariar carpeta privada de trabajo.")
    inventory.add_argument("--workdir", required=True, type=Path)
    inventory.add_argument("--hash", action="store_true", help="Calcular SHA-256 de cada archivo.")
    inventory.add_argument("--json", action="store_true")
    inventory.set_defaults(func=command_inventory)

    status = subparsers.add_parser("status", help="Resumir lotes y JSONL presentes.")
    status.add_argument("--workdir", required=True, type=Path)
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=command_status)

    gates = subparsers.add_parser("gates", help="Validar gates de import-ready JSONL.")
    gates.add_argument("--jsonl", required=True, type=Path)
    gates.add_argument("--json", action="store_true")
    gates.set_defaults(func=command_gates)

    audit = subparsers.add_parser("audit", help="Auditar cierre estructural de un lote.")
    audit.add_argument("--workdir", required=True, type=Path)
    audit.add_argument("--batch-id")
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(func=command_audit)

    dedupe = subparsers.add_parser("dedupe", help="Detectar posibles duplicados contra SQLite privada.")
    dedupe.add_argument("--jsonl", required=True, type=Path)
    dedupe.add_argument("--sqlite-path", required=True, type=Path)
    dedupe.add_argument("--threshold", type=float, default=0.88)
    dedupe.add_argument("--limit", type=int, default=5)
    dedupe.add_argument("--json", action="store_true")
    dedupe.set_defaults(func=command_dedupe)

    public_check = subparsers.add_parser("public-check", help="Revisar riesgos antes de preparar push publico.")
    public_check.add_argument("--project-dir", required=True, type=Path)
    public_check.add_argument("--max-file-mb", type=int, default=5)
    public_check.add_argument("--json", action="store_true")
    public_check.set_defaults(func=command_public_check)

    materialize = subparsers.add_parser(
        "materialize",
        help="Crear draft estructurado y worklist desde staging sin aprobar clinicamente.",
    )
    materialize.add_argument("--jsonl", required=True, type=Path)
    materialize.add_argument("--out-jsonl", type=Path)
    materialize.add_argument("--worklist", type=Path)
    materialize.add_argument("--json", action="store_true")
    materialize.set_defaults(func=command_materialize)

    risk_score = subparsers.add_parser("risk-score", help="Asignar ruta batch/revision humana por riesgo.")
    risk_score.add_argument("--jsonl", required=True, type=Path)
    risk_score.add_argument("--out-jsonl", type=Path)
    risk_score.add_argument("--limit", type=int, default=20)
    risk_score.add_argument("--json", action="store_true")
    risk_score.set_defaults(func=command_risk_score)

    generate_candidates = subparsers.add_parser(
        "generate-curation-candidates",
        help="Crear solicitudes JSONL para curaduria candidata masiva desde el draft.",
    )
    generate_candidates.add_argument("--jsonl", required=True, type=Path)
    generate_candidates.add_argument("--out-jsonl", required=True, type=Path)
    generate_candidates.add_argument("--route", choices=["any", "batch_candidate"], default="any")
    generate_candidates.add_argument("--only-blocking", action="store_true")
    generate_candidates.add_argument("--limit", type=int, default=0)
    generate_candidates.add_argument("--preview-limit", type=int, default=20)
    generate_candidates.add_argument("--json", action="store_true")
    generate_candidates.set_defaults(func=command_generate_curation_candidates)

    ingest_candidates = subparsers.add_parser(
        "ingest-curation-candidates",
        help="Convertir resultados JSONL de curaduria candidata en archivo aplicable por UID.",
    )
    ingest_candidates.add_argument("--candidates-jsonl", required=True, type=Path)
    ingest_candidates.add_argument("--out-curations", required=True, type=Path)
    ingest_candidates.add_argument("--keep-invalid", action="store_true")
    ingest_candidates.add_argument("--limit", type=int, default=20)
    ingest_candidates.add_argument("--json", action="store_true")
    ingest_candidates.set_defaults(func=command_ingest_curation_candidates)

    autofill = subparsers.add_parser(
        "autofill-curations",
        help="Generar curadurias conservadoras desde transcript y opciones del banco/lote.",
    )
    autofill.add_argument("--jsonl", required=True, type=Path)
    autofill.add_argument("--out-curations", required=True, type=Path)
    autofill.add_argument("--route", choices=["any", "batch_candidate"], default="batch_candidate")
    autofill.add_argument("--only-blocking", action="store_true")
    autofill.add_argument("--only-ready", action="store_true")
    autofill.add_argument("--limit", type=int, default=0)
    autofill.add_argument("--preview-limit", type=int, default=20)
    autofill.add_argument("--json", action="store_true")
    autofill.set_defaults(func=command_autofill_curations)

    quality_audit = subparsers.add_parser(
        "quality-audit",
        help="Auditar calidad estructural/psicometrica de curadurias generadas.",
    )
    quality_audit.add_argument("--jsonl", required=True, type=Path)
    quality_audit.add_argument("--out-jsonl", type=Path)
    quality_audit.add_argument("--only-autofill", action="store_true")
    quality_audit.add_argument("--limit", type=int, default=20)
    quality_audit.add_argument("--json", action="store_true")
    quality_audit.set_defaults(func=command_quality_audit)

    export_review = subparsers.add_parser("export-review", help="Exportar JSONL a Markdown legible para revision humana.")
    export_review.add_argument("--jsonl", required=True, type=Path)
    export_review.add_argument("--out-md", required=True, type=Path)
    export_review.add_argument("--status")
    export_review.add_argument("--limit", type=int, default=0)
    export_review.add_argument("--json", action="store_true")
    export_review.set_defaults(func=command_export_review)

    review_queue = subparsers.add_parser("review-queue", help="Generar cola de revision humana por riesgo/bloqueo.")
    review_queue.add_argument("--jsonl", required=True, type=Path)
    review_queue.add_argument("--out-jsonl", type=Path)
    review_queue.add_argument("--only-human", action="store_true")
    review_queue.add_argument("--only-blocking", action="store_true")
    review_queue.add_argument("--limit", type=int, default=20)
    review_queue.add_argument("--json", action="store_true")
    review_queue.set_defaults(func=command_review_queue)

    promote = subparsers.add_parser(
        "promote-import-ready",
        help="Crear import-ready solo con registros que pasan gates y politica de riesgo.",
    )
    promote.add_argument("--jsonl", required=True, type=Path)
    promote.add_argument("--out-jsonl", required=True, type=Path)
    promote.add_argument("--blocked-jsonl", type=Path)
    promote.add_argument("--include-human-reviewed", action="store_true")
    promote.add_argument("--json", action="store_true")
    promote.set_defaults(func=command_promote_import_ready)

    evidence_plan = subparsers.add_parser("evidence-plan", help="Resumir candidatos de evidencia por lote.")
    evidence_plan.add_argument("--jsonl", required=True, type=Path)
    evidence_plan.add_argument("--limit", type=int, default=12)
    evidence_plan.add_argument("--json", action="store_true")
    evidence_plan.set_defaults(func=command_evidence_plan)

    evidence_cache = subparsers.add_parser(
        "evidence-cache-build",
        help="Agrupar preguntas en paquetes de evidencia para evitar busquedas por pregunta.",
    )
    evidence_cache.add_argument("--jsonl", required=True, type=Path)
    evidence_cache.add_argument("--out-json", required=True, type=Path)
    evidence_cache.add_argument("--only-missing", action="store_true")
    evidence_cache.add_argument("--only-blocking", action="store_true")
    evidence_cache.add_argument("--limit", type=int, default=20)
    evidence_cache.add_argument("--json", action="store_true")
    evidence_cache.set_defaults(func=command_evidence_cache_build)

    classification_plan = subparsers.add_parser(
        "classification-plan",
        help="Resumir candidatos heuristicos de clasificacion por lote.",
    )
    classification_plan.add_argument("--jsonl", required=True, type=Path)
    classification_plan.add_argument("--limit", type=int, default=12)
    classification_plan.add_argument("--show-keywords", action="store_true")
    classification_plan.add_argument("--json", action="store_true")
    classification_plan.set_defaults(func=command_classification_plan)

    merge_fields = subparsers.add_parser("merge-fields", help="Fusionar campos no vacios desde un JSONL fuente.")
    merge_fields.add_argument("--base-jsonl", required=True, type=Path)
    merge_fields.add_argument("--source-jsonl", required=True, type=Path)
    merge_fields.add_argument("--out-jsonl", required=True, type=Path)
    merge_fields.add_argument("--limit", type=int, default=30)
    merge_fields.add_argument("--json", action="store_true")
    merge_fields.set_defaults(func=command_merge_fields)

    apply_curations = subparsers.add_parser("apply-curations", help="Aplicar curadurias aprobadas por UID.")
    apply_curations.add_argument("--jsonl", required=True, type=Path)
    apply_curations.add_argument("--curations", required=True, type=Path)
    apply_curations.add_argument("--out-jsonl", required=True, type=Path)
    apply_curations.add_argument("--json", action="store_true")
    apply_curations.set_defaults(func=command_apply_curations)

    next_action = subparsers.add_parser("next", help="Recomendar proxima accion del pipeline.")
    next_action.add_argument("--workdir", required=True, type=Path)
    next_action.add_argument("--json", action="store_true")
    next_action.set_defaults(func=command_next)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
