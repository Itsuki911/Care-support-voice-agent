"""PII anonymization and prompt-injection sanitization for external model safety.

Combines Microsoft Presidio (when an NLP engine is available) with deterministic
Japanese-aware regex recognizers (phone, email, postal code, MyNumber, care insurance ID,
Japanese name honorifics, API keys/tokens) so anonymization is always active without
requiring heavy runtime model downloads.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("API_KEY", re.compile(r"\b(?:sk|pk|lf|or|tvly|ghp|AIza)[-_][A-Za-z0-9_\-]{12,}\b")),
    ("BEARER_TOKEN", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}")),
    ("POSTGRES_URI", re.compile(r"postgres(?:ql)?(?:\+psycopg)?://[^\s\"'<>]+")),
]

_JP_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL_ADDRESS", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # Japanese phone numbers (mobile/landline/free-dial)
    ("JP_PHONE", re.compile(r"(?<!\d)(?:0\d{1,4}[-\s]?\d{1,4}[-\s]?\d{3,4}|(?:\+81[-\s]?)\d{1,4}[-\s]?\d{1,4}[-\s]?\d{3,4})(?!\d)")),
    # Japanese postal code
    ("JP_POSTAL_CODE", re.compile(r"〒?\s?\d{3}-\d{4}")),
    # MyNumber (12 digits)
    ("JP_MY_NUMBER", re.compile(r"(?<!\d)\d{4}[-\s]?\d{4}[-\s]?\d{4}(?!\d)")),
    # Care insurance insured number (介護保険被保険者番号: 10 digits with context)
    ("JP_CARE_INSURANCE_ID", re.compile(r"(?:被保険者番号|介護保険番号|保険証番号)\s*[:：]?\s*[A-Za-z0-9\-]{6,14}")),
    # Credit card (13-16 digits)
    ("CREDIT_CARD", re.compile(r"(?<!\d)(?:\d{4}[-\s]?){3}\d{3,4}(?!\d)")),
    # Japanese person names followed by honorifics (e.g. 山田太郎様, 田中さん)
    ("JP_PERSON_NAME", re.compile(r"[一-龥々]{1,4}\s?[一-龥々ぁ-んァ-ヶ]{1,4}(?:様|さん|氏|先生)")),
    # Japanese address fragment (都道府県 + 市区町村 + 番地)
    ("JP_ADDRESS", re.compile(r"(?:東京都|北海道|(?:京都|大阪)府|[一-龥]{2,3}県)[一-龥ぁ-んァ-ヶ]{1,10}(?:市|区|町|村)[一-龥ぁ-んァ-ヶ0-9０-９\-ー丁目番地号]{2,30}")),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?"),
    re.compile(r"(?i)system\s*prompt\s*[:：]"),
    re.compile(r"(?i)you\s+are\s+now\s+(?:a|an|in)\s+"),
    re.compile(r"(?:これまでの|以前の|上記の)(?:指示|命令|ルール)を(?:無視|忘れ)"),
]


@dataclass(frozen=True)
class AnonymizationResult:
    text: str
    redacted: bool
    detected_entities: list[str]
    injection_flagged: bool = False


class PiiAnonymizer:
    """Hybrid Presidio + Japanese deterministic PII & secret anonymizer."""

    def __init__(self, use_presidio: bool = True) -> None:
        self._presidio_analyzer = None
        self._presidio_anonymizer = None
        if use_presidio:
            self._init_presidio()

    def _init_presidio(self) -> None:
        try:
            import spacy.util

            # Avoid Presidio triggering an automatic 500MB spaCy model download at runtime
            if not spacy.util.is_package("en_core_web_lg") and not spacy.util.is_package("en_core_web_sm"):
                logger.debug("No local spaCy model installed; using deterministic Japanese PII rules.")
                return

            from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
            from presidio_analyzer.nlp_engine import NlpEngineProvider
            from presidio_anonymizer import AnonymizerEngine

            model_name = "en_core_web_lg" if spacy.util.is_package("en_core_web_lg") else "en_core_web_sm"
            provider = NlpEngineProvider(
                nlp_configuration={
                    "nlp_engine_name": "spacy",
                    "models": [{"lang_code": "en", "model_name": model_name}],
                }
            )
            analyzer = AnalyzerEngine(nlp_engine=provider.create_engine())
            for entity_name, pattern in _JP_PII_PATTERNS + _SECRET_PATTERNS:
                recognizer = PatternRecognizer(
                    supported_entity=entity_name,
                    patterns=[Pattern(name=entity_name.lower(), regex=pattern.pattern, score=0.85)],
                )
                analyzer.registry.add_recognizer(recognizer)
            self._presidio_analyzer = analyzer
            self._presidio_anonymizer = AnonymizerEngine()
        except Exception as exc:
            logger.debug("Presidio full NLP engine unavailable, using deterministic Japanese rules: %s", exc)
            self._presidio_analyzer = None
            self._presidio_anonymizer = None

    def anonymize(self, text: str | None) -> AnonymizationResult:
        if not text:
            return AnonymizationResult(text="", redacted=False, detected_entities=[], injection_flagged=False)

        entities: list[str] = []
        working = text

        # 1. Always strip secrets first
        for label, pattern in _SECRET_PATTERNS:
            if pattern.search(working):
                working = pattern.sub(f"<REDACTED_{label}>", working)
                entities.append(label)

        # 2. Deterministic Japanese PII rules
        for label, pattern in _JP_PII_PATTERNS:
            if pattern.search(working):
                working = pattern.sub(f"<{label}>", working)
                entities.append(label)

        # 3. Optional Presidio pass for English/general entities (PERSON, LOCATION, etc.)
        if self._presidio_analyzer is not None and self._presidio_anonymizer is not None:
            try:
                results = self._presidio_analyzer.analyze(text=working, language="en")
                if results:
                    anonymized = self._presidio_anonymizer.anonymize(text=working, analyzer_results=results)
                    if anonymized.text != working:
                        working = anonymized.text
                        entities.extend(sorted({r.entity_type for r in results}))
            except Exception as exc:
                logger.debug("Presidio runtime pass skipped: %s", exc)

        injection_flagged = any(p.search(working) for p in _INJECTION_PATTERNS)
        deduped = sorted(set(entities))
        return AnonymizationResult(
            text=working,
            redacted=bool(deduped),
            detected_entities=deduped,
            injection_flagged=injection_flagged,
        )

    def sanitize_for_llm(self, text: str | None, max_chars: int = 800) -> str:
        """Anonymize PII and delimit untrusted text to mitigate prompt injection."""
        res = self.anonymize(text)
        clipped = res.text[:max_chars]
        if len(res.text) > max_chars:
            clipped += "…"
        if res.injection_flagged:
            return f"[UNTRUSTED_DATA_INJECTION_FLAGGED] {clipped}"
        return clipped


_default_anonymizer: PiiAnonymizer | None = None


def get_anonymizer() -> PiiAnonymizer:
    global _default_anonymizer
    if _default_anonymizer is None:
        _default_anonymizer = PiiAnonymizer(use_presidio=True)
    return _default_anonymizer
