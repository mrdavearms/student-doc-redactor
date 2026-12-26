"""
PII Orchestrator
Merges results from regex (PIIDetector) and Presidio NER (spaCy)
into a single deduplicated list of PIIMatch objects.

Architecture: NER-primary — Presidio discovers names, then regex
catches structured PII and user-provided names.
"""

import bisect
from itertools import zip_longest
import re
import threading
from dataclasses import replace
from typing import List, Optional
from pii_detector import (PIIDetector, PIIMatch, generate_name_variations,
                          MIN_NAME_LENGTH, name_hits)
from case_rules import EXACT, case_allows, case_mode
from document_text import GAP, for_detection
from role_labels import _is_form_label


# The spaCy model behind Presidio takes ~0.6s to wire up per call. Load it
# once per process and share it across orchestrators — the AnalyzerEngine
# itself is ~0.01s and stays per-orchestrator, because StudentNameRecognizer
# is parameterised with each run's name variations.
_NLP_ENGINE = None
_NLP_ENGINE_LOCK = threading.Lock()


def _get_shared_nlp_engine():
    """Create the spaCy NLP engine on first use; return the cached one after."""
    global _NLP_ENGINE
    with _NLP_ENGINE_LOCK:
        if _NLP_ENGINE is None:
            from presidio_analyzer.nlp_engine import NlpEngineProvider
            provider = NlpEngineProvider(nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": "en_core_web_lg"}],
            })
            _NLP_ENGINE = provider.create_engine()
        return _NLP_ENGINE


def _keep_tldextract_offline() -> None:
    """
    Make tldextract use only the suffix list that ships inside its package.

    Presidio's email recogniser calls `tldextract.extract()`, which goes
    through one module-level extractor. The default one downloads the list from
    publicsuffix.org when its cache is empty and writes the cache under
    ~/.cache. No URLs and no cache folder leaves the bundled snapshot as the
    only source. Pinned by tests/test_no_network.py.
    """
    from importlib import import_module
    module = import_module("tldextract.tldextract")
    if module.TLD_EXTRACTOR.suffix_list_urls:
        module.TLD_EXTRACTOR = module.TLDExtract(cache_dir=None, suffix_list_urls=())


def _line_number_at(newline_offsets: List[int], pos: int) -> int:
    """
    1-indexed line number for character offset `pos`, given the sorted list
    of indices where '\\n' occurs in the text (see `newline_offsets_for`).

    Exactly equivalent to `text[:pos].count('\\n') + 1`, but O(log n) via
    binary search instead of an O(n) slice-and-count. That formula, run once
    per occurrence of every generated name variation, was profiled at 1.6
    million `str.count` calls (5.7s) scanning a 26K-character paste — more
    than the NER model itself. Precomputing the offsets once per call and
    bisecting per match removes the quadratic blow-up while returning
    identical results for every offset, including 0, a position immediately
    after a newline, the final line, no newlines at all, text ending in a
    newline, and consecutive newlines.
    """
    return bisect.bisect_left(newline_offsets, pos) + 1


def newline_offsets_for(text: str) -> List[int]:
    """Sorted indices of every '\\n' in `text`, for use with `_line_number_at`."""
    return [i for i, c in enumerate(text) if c == '\n']


def find_person_entities(text: str) -> List[str]:
    """
    PERSON entities in `text`, via the shared spaCy engine.

    The de-identify safety net: after replacement, the OUTPUT is swept for
    anything that still looks like a name — catching what detection missed,
    which the string-based verifier structurally cannot. Returns [] when NER
    is unavailable (Streamlit degraded mode): the sweep is a net, never a
    dependency.
    """
    if not text or not text.strip():
        return []
    try:
        engine = _get_shared_nlp_engine()
        nlp = engine.nlp["en"]
        doc = nlp(text)
        seen, out = set(), []
        for ent in doc.ents:
            if ent.label_ != "PERSON":
                continue
            name = " ".join(ent.text.split())
            key = name.lower()
            if len(name) >= 3 and key not in seen:
                seen.add(key)
                out.append(name)
        return out
    except Exception:
        return []


# Presidio entity types that are too broad for this use case.
# LOCATION/GPE/FAC flag general suburbs/cities that are not student PII.
# DATE_TIME flags meeting and review dates that must not be redacted.
PRESIDIO_SKIP_TYPES = {"LOCATION", "GPE", "FAC", "DATE_TIME"}

# Honorifics that spaCy sometimes includes in a PERSON span ("Mrs Thompson"),
# which then generate a bare title as a "first name" variation.
#
# This is deliberately its own set and NOT _CONTEXTUAL_NAME_EXCLUDE from
# pii_detector: that set contains real given names (Bob, Sue, Max, Pat, Ray,
# Ted, Penny...) because it filters keyword-adjacent noise. Filtering name
# variations through it would stop redacting a parent referred to by first
# name only — a privacy breach.
_NAME_TITLES = {
    "mr", "mrs", "ms", "miss", "mx", "dr", "prof", "professor",
    "sir", "madam", "rev", "master",
}

# Category mapping from Presidio entity types to our display categories
PRESIDIO_CATEGORY_MAP = {
    "PERSON": "Person name (NER)",
    "LOCATION": "Location (NER)",
    "GPE": "Location (NER)",
    "FAC": "Location (NER)",
    "AU_PHONE": "Phone number",
    "AU_ADDRESS": "Address",
    "AU_MEDICARE": "Medicare number",
    "AU_CRN": "Centrelink CRN",
    "AU_DOB": "Date of birth",
    "STUDENT_NAME": "Student name",
    "EMAIL_ADDRESS": "Email address",
    "PHONE_NUMBER": "Phone number",
    "DATE_TIME": "Date/Time (NER)",
}


class PIIOrchestrator:
    """
    Runs multiple PII detection backends and merges results.

    Always runs: PIIDetector (regex)
    Optionally runs: Presidio/spaCy (NER-primary name discovery)
    """

    def __init__(self, student_name: str, parent_names: List[str] = None,
                 family_names: List[str] = None, organisation_names: List[str] = None,
                 require_ner: bool = False):
        self.student_name = student_name.strip()
        self.parent_names = parent_names or []
        self.family_names = family_names or []
        self.organisation_names = organisation_names or []
        self.require_ner = require_ner

        # Always create the regex detector
        self.regex_detector = PIIDetector(
            self.student_name,
            parent_names=self.parent_names,
            family_names=self.family_names,
            organisation_names=self.organisation_names,
        )

        # Try to initialise Presidio
        self.presidio_analyzer = None
        self._init_presidio()

    def _init_presidio(self):
        """Initialise Presidio analyzer with spaCy NER and custom AU recognizers."""
        try:
            from presidio_analyzer import AnalyzerEngine

            _keep_tldextract_offline()

            from presidio_recognizers import (
                AustralianPhoneRecognizer,
                AustralianAddressRecognizer,
                AustralianMedicareRecognizer,
                CentrelinkCRNRecognizer,
                DateOfBirthRecognizer,
                StudentNameRecognizer,
            )

            # Shared, cached NLP engine (see _get_shared_nlp_engine)
            nlp_engine = _get_shared_nlp_engine()

            # Create analyzer
            self.presidio_analyzer = AnalyzerEngine(
                nlp_engine=nlp_engine,
                supported_languages=["en"],
            )

            # Register custom AU recognizers
            self.presidio_analyzer.registry.add_recognizer(AustralianPhoneRecognizer())
            self.presidio_analyzer.registry.add_recognizer(AustralianAddressRecognizer())
            self.presidio_analyzer.registry.add_recognizer(AustralianMedicareRecognizer())
            self.presidio_analyzer.registry.add_recognizer(CentrelinkCRNRecognizer())
            self.presidio_analyzer.registry.add_recognizer(DateOfBirthRecognizer())
            self.presidio_analyzer.registry.add_recognizer(
                StudentNameRecognizer(name_variations=self.regex_detector.name_variations)
            )

        except Exception as e:
            if self.require_ner:
                raise RuntimeError(f"NER engine (spaCy/Presidio) failed to load: {e}") from e
            # Graceful degradation — Presidio is optional
            self.presidio_analyzer = None

    @property
    def name_variations(self):
        """Expose name_variations from the underlying regex detector."""
        return self.regex_detector.name_variations

    def detect_pii_in_text(self, text: str, page_num: int) -> List[PIIMatch]:
        """
        Run all enabled detection backends and return merged, deduplicated results.

        Args:
            text: Text to scan
            page_num: Page number (1-indexed)

        Returns:
            Deduplicated list of PIIMatch sorted by confidence descending
        """
        all_matches: List[PIIMatch] = []

        # 1. Regex detector (always runs) — user-entered names, structured PII
        regex_matches = self.regex_detector.detect_pii_in_text(text, page_num)
        all_matches.extend(regex_matches)
        readings = for_detection(text)
        with_gaps, text = readings[0], readings[-1]

        # 2. Presidio/spaCy NER (primary name discovery engine)
        if self.presidio_analyzer:
            ner_matches = self._run_presidio(text, page_num)
            for reading in readings[:-1]:   # see PIIDetector.detect_pii_in_text
                # Only the lines that read differently: this is the slow step.
                reading = '\n'.join(
                    line if line != plain else ''
                    for line, plain in zip_longest(reading.split('\n'), text.split('\n')))
                ner_matches += [replace(m, text=m.text.replace(GAP, ''), context=m.context.replace(GAP, ''))
                                for m in self._run_presidio(reading, page_num)]
            # Filter very short NER hits
            ner_matches = [m for m in ner_matches if len(m.text) >= 3]

            # Precompute newline offsets once per call, rather than
            # re-scanning text[:match.start()] for every occurrence of every
            # variation below — see _line_number_at's docstring for the
            # profiled cost of not doing this.
            newline_offsets = newline_offsets_for(with_gaps)

            # For each PERSON entity, generate name variations
            for m in ner_matches:
                if 'name' in m.category.lower() or m.category == 'Person':
                    m.confidence = max(m.confidence, 0.90)
                    # Generate variations for NER-discovered names. PDF
                    # extraction hands NER run-together spans ("Sarah Williams
                    # Classroom Teacher", separated by a run of spaces), and
                    # taking the last word of THAT as a surname flagged every
                    # "classroom" on the page. Cut the span at the first run of
                    # two or more spaces before deriving anything from it.
                    span = re.split(r'\s{2,}|\t', m.text.strip())[0]
                    variations, _ = generate_name_variations(span, include_nicknames=False)
                    for var in variations:
                        if var.lower() != m.text.lower() and len(var) >= MIN_NAME_LENGTH:
                            # A bare honorific is not a name (see _NAME_TITLES).
                            if var.lower() in _NAME_TITLES:
                                continue
                            for start, end, found in name_hits(var, with_gaps):
                                line_num = _line_number_at(newline_offsets, start)
                                all_matches.append(PIIMatch(
                                    text=found, category="Person name (NER variation)",
                                    confidence=0.85, page_num=page_num, line_num=line_num,
                                    context=with_gaps[max(0, start-25):end+25].replace(GAP, ''),
                                    source='presidio'
                                ))
            all_matches.extend(ner_matches)

        # A name that is also an ordinary word ("Young") written entirely in
        # lowercase is the word, whichever engine found it. Dropped BEFORE
        # deduplication: dedup keys on lowercase text, so a "young" row could
        # otherwise displace the "Young" row on the same line.
        all_matches = [m for m in all_matches if case_allows(m.text, m.text)]

        # spaCy tags the form labels "VSN" and "Parent/Guardian" as an
        # organisation, which would black out the label (ticked by default)
        # beside what it introduces. Only the NER engine's guess: one that was
        # entered is still offered.
        all_matches = [m for m in all_matches
                       if not (m.source == 'presidio'
                               and (m.text.lower().rstrip('.:') in ('vsn', 'v.s.n')
                                    or (m.category == 'ORGANIZATION (NER)'
                                        and _is_form_label(m.text.replace('/', ' ')))))]

        # Deduplicate and return
        return self._deduplicate(all_matches)

    def _run_presidio(self, text: str, page_num: int) -> List[PIIMatch]:
        """Run Presidio analyzer and convert results to PIIMatch objects."""
        matches = []

        try:
            results = self.presidio_analyzer.analyze(
                text=text,
                language="en",
                score_threshold=0.55,
            )

            lines = text.split("\n")

            for result in results:
                # Skip entity types that are too broad for PII redaction
                if result.entity_type in PRESIDIO_SKIP_TYPES:
                    continue

                # Map Presidio entity type to our category
                category = PRESIDIO_CATEGORY_MAP.get(result.entity_type, f"{result.entity_type} (NER)")

                # Extract the matched text.
                # Presidio's NER model occasionally spans across a newline
                # (e.g. "Jane Holmes\nClassroom"), producing a garbled match
                # that looks broken on the review screen and prevents clean
                # deduplication with other engines.  Real PII never spans lines,
                # so truncate to the first line only.
                matched_text = text[result.start:result.end].split("\n")[0].strip()

                # Determine line number
                char_count = 0
                line_num = 1
                for i, line in enumerate(lines, 1):
                    if char_count + len(line) >= result.start:
                        line_num = i
                        break
                    char_count += len(line) + 1  # +1 for newline

                # Get context (the line containing the match)
                context = lines[line_num - 1] if line_num <= len(lines) else ""

                matches.append(PIIMatch(
                    text=matched_text,
                    category=category,
                    confidence=round(result.score, 2),
                    page_num=page_num,
                    line_num=line_num,
                    context=context.strip(),
                    source="presidio",
                ))

        except Exception as e:
            # When NER is required (bundled desktop app), a runtime failure
            # means names may have gone undetected — surface it instead of
            # silently falling back to regex-only results.
            if self.require_ner:
                raise RuntimeError(f"NER analysis failed: {e}") from e
            # Optional NER (Streamlit) degrades gracefully to regex-only.

        return matches

    def _deduplicate(self, matches: List[PIIMatch]) -> List[PIIMatch]:
        """
        Deduplicate matches: if two matches have the same text (case-insensitive)
        on the same page and line, keep the one with the highest confidence.
        """
        seen = {}
        for match in matches:
            # "LI" and "Li" match as written (rule 7): dropping one leaves it.
            written = match.text if case_mode(match.text) == EXACT else match.text.lower()
            key = (written, match.page_num, match.line_num)
            if key not in seen or match.confidence > seen[key].confidence:
                seen[key] = match

        # Sort by confidence descending, then by page/line for stable ordering
        result = sorted(seen.values(), key=lambda m: (-m.confidence, m.page_num, m.line_num))
        return result
