"""LLM API service producing strict structured JSON extraction and synthesized reports."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.config import Settings
from app.schemas.ai import ReportCategoryLiteral, UtteranceExtraction

logger = logging.getLogger(__name__)


CATEGORY_RULES: list[tuple[ReportCategoryLiteral, tuple[str, ...]]] = [
    ("Pricing Discussion", ("price", "pricing", "quote", "quotation", "discount", "annual", "seat", "contract", "cost", "billing", "package", "onboarding", "enterprise software")),
    ("Objection Log", ("objection", "concern", "blocker", "security", "soc2", "hipaa", "sso", "worried", "pushback", "compliance")),
    ("Competitor Intel", ("competitor", "competing", "alternative", "switched from", "fieldcraft", "evaluating")),
    ("Support Escalation", ("bug", "outage", "down", "escalation", "urgent issue", "ticket", "broken", "latency", "support")),
    ("Opportunity Update", ("deal", "stage", "pipeline", "close", "pilot", "poc", "expansion", "upgrade", "renewal", "budget", "demonstration", "demo", "integration", "sap", "timeline", "enquiry", "inquiry")),
    ("Visit Summary", ("met with", "visited", "on-site", "call with", "spoke with", "meeting", "qbr", "workshop")),
]


class LLMService:
    """Structured JSON LLM client supporting OpenAI-compatible, Gemini, and deterministic mock/fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def live_enabled(self) -> bool:
        return self.settings.llm_provider in ("openai_compatible", "gemini") and bool(
            self.settings.llm_api_key
        )

    def _call_live_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any] | None:
        if not self.live_enabled:
            return None

        for attempt in range(2):
            try:
                if self.settings.llm_provider == "openai_compatible":
                    url = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
                    headers = {"Authorization": f"Bearer {self.settings.llm_api_key}"}
                    payload = {
                        "model": self.settings.llm_model,
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    }
                    with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
                        resp = client.post(url, headers=headers, json=payload)
                        resp.raise_for_status()
                        content = resp.json()["choices"][0]["message"]["content"]
                        parsed = json.loads(content)
                        if isinstance(parsed, dict):
                            return parsed
                        raise ValueError("LLM response was not a JSON object")

                if self.settings.llm_provider == "gemini":
                    model = self.settings.llm_model or "gemini-3.5-flash-lite"
                    url = (
                        f"https://generativelanguage.googleapis.com/v1beta/models/"
                        f"{model}:generateContent"
                    )
                    headers = {"x-goog-api-key": self.settings.llm_api_key}
                    payload = {
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                        "generationConfig": {
                            "temperature": 0.0,
                            "responseMimeType": "application/json",
                        },
                    }
                    with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
                        resp = client.post(url, headers=headers, json=payload)
                        resp.raise_for_status()
                        parts = resp.json()["candidates"][0]["content"]["parts"]
                        text = next(
                            (p["text"] for p in parts if not p.get("thought") and "text" in p),
                            parts[-1]["text"],
                        )
                        parsed = json.loads(text)
                        if isinstance(parsed, dict):
                            return parsed
                        raise ValueError("Gemini response was not a JSON object")
            except httpx.HTTPStatusError as exc:
                logger.warning("LLM HTTP error on attempt %s (%s)", attempt + 1, exc.response.status_code)
                if 400 <= exc.response.status_code < 500:
                    break
            except Exception as exc:
                logger.warning("LLM request attempt %s failed (%s)", attempt + 1, exc)
        return None

    def extract_utterance(
        self,
        transcript: str,
        known_customers: list[str],
        active_customer_name: str | None = None,
    ) -> UtteranceExtraction:
        """Extract all 14 structured sales intelligence fields from a complete utterance."""
        normalized_transcript = self._normalize_asr_text(transcript.strip())
        core_text = self._strip_conversational_prefix(normalized_transcript)
        core_lower = core_text.lower()

        # Deterministic fast-paths for unambiguous workspace commands, EOD summaries, explicit task creation, and follow-up declines
        if self.is_clear_workspace_request(normalized_transcript):
            return UtteranceExtraction(
                intent="clear_workspace",
                interaction_summary="Requested to clear all records and start a fresh day.",
                confidence=0.96,
            )

        no_lead_lower = re.sub(r"^(?:no|nope|nah)\s*,?\s*", "", core_lower).strip()
        eod_phrases = (
            "end of day summary",
            "daily summary",
            "summarize my day",
            "summarize the day",
            "summarize yesterday",
            "summary of my day",
            "summary for today",
            "end-of-day",
            "daily briefing",
            "recap today",
            "recap yesterday",
        )
        if any(kw in no_lead_lower for kw in eod_phrases):
            cust_name, comp_name = self._detect_customer(core_text, known_customers, active_customer_name)
            return UtteranceExtraction(
                intent="end_of_day_summary",
                customer_name=cust_name,
                company_name=comp_name,
                interaction_summary="Requested end-of-day summary.",
                deadlines=self._extract_deadlines(core_text),
                confidence=0.95,
            )

        if re.match(r"^(?:no|nope)\b", core_lower) and any(
            w in core_lower for w in ("no task", "no tasks", "no follow", "nothing", "skip", "don't add", "do not add")
        ):
            cust_name, comp_name = self._detect_customer(core_text, known_customers, active_customer_name)
            return UtteranceExtraction(
                intent="general_question",
                customer_name=cust_name,
                company_name=comp_name,
                interaction_summary="Declined creating a follow-up task.",
                confidence=0.93,
            )

        schema_json = json.dumps(UtteranceExtraction.model_json_schema())
        system_prompt = (
            "You are SiteScribe's structured sales NLU engine. Analyze the salesperson's complete utterance "
            "and return ONLY valid JSON conforming to this schema:\n"
            f"{schema_json}\n\n"
            "STRICT RULES:\n"
            "1. Never invent customer names, deadlines, commitments, or objections not stated in the utterance.\n"
            "2. Choose intent strictly from: customer_update, create_report, retrieve_information, create_task, "
            "complete_task, schedule_activity, reschedule_activity, general_question, end_of_day_summary, delete_report, clear_workspace.\n"
            "   - Use customer_update when reporting a customer visit/call/update (even if the customer says 'they want...'). "
            "NEVER reuse active_customer_name when ANY customer or company name is mentioned in the utterance (e.g. 'at XYZ Technology', 'called PQR Industries'). Only use active_customer_name when the utterance relies solely on pronouns ('they'/'them') with no company named.\n"
            "   - Normalize spelled-out company initials cleanly (e.g. 'a b c Enterprises' -> 'ABC Enterprises', 'x y z Technology' -> 'XYZ Technology').\n"
            "   - Use create_task when the salesperson states their own tasks/follow-ups, lists today's plan, explicitly says 'create a task'/'add a task'/'create it now with the title...', OR combines scheduling a meeting with creating a preparation/follow-up task (put EVERY scheduled meeting and task as separate items in follow_up_actions with matching deadlines).\n"
            "   - NEVER use customer_update when the salesperson is explicitly asking SiteScribe to create/add/schedule an internal task or meeting for themselves.\n"
            "   - Use schedule_activity when asked to schedule/book a meeting, discussion, or call (even without a date yet, e.g. 'yes schedule it', 'schedule the technical discussion').\n"
            "   - Use complete_task ONLY when explicitly asked to mark a task complete/done (never when saying 'intended to'/'need to').\n"
            "   - Use retrieve_information for questions about today's plan, pending/overdue tasks, next action, customer history, or requests to analyze/review a customer's report.\n"
            "   - Use delete_report when asked to delete a specific company's report; use clear_workspace only when asked to wipe everything.\n"
            "3. Choose report_category from: Pricing Discussion, Opportunity Update, Objection Log, Visit Summary, "
            "Competitor Intel, Support Escalation (or null if non-report intent).\n"
            "4. Write interaction_summary as concise, clean third-person business prose summarizing verified facts (never echo raw filler).\n"
            "5. Populate missing_information (e.g. ['customer name']) if critical details needed to execute the intent are missing."
        )
        user_prompt = json.dumps(
            {
                "utterance": core_text,
                "known_customers": known_customers[:60],
                "active_customer_name": active_customer_name,
            }
        )

        raw = self._call_live_json(system_prompt, user_prompt)
        if raw is not None:
            try:
                parsed = UtteranceExtraction.model_validate(raw)
                if parsed.customer_name and parsed.customer_name.strip().lower() in ("null", "none", "unknown", ""):
                    parsed.customer_name = None
                if parsed.company_name and parsed.company_name.strip().lower() in ("null", "none", "unknown", ""):
                    parsed.company_name = None
                if not parsed.customer_name and parsed.company_name:
                    parsed.customer_name = parsed.company_name

                # Guard against LLM reusing active_customer_name when an explicit company is named in the utterance
                explicit_cust, _ = self._detect_customer(core_text, known_customers, None)
                if explicit_cust and (
                    not parsed.customer_name
                    or (
                        active_customer_name
                        and parsed.customer_name.lower() == active_customer_name.lower()
                        and explicit_cust.lower() != active_customer_name.lower()
                    )
                ):
                    parsed.customer_name = explicit_cust
                    parsed.company_name = explicit_cust

                # Override misclassified explicit task creation or compound schedule+task commands
                has_explicit_task_cmd = bool(
                    re.search(
                        r"\b(?:create|add|make|set)\s+(?:a\s+|an\s+|the\s+|this\s+|it\s+)?(?:now\s+)?(?:(?:new|pending|preparation)\s+)?(?:task|reminder)\b"
                        r"|\bcreate\s+it\s+(?:now\s+)?with\s+the\s+title\b",
                        core_lower,
                    )
                )
                if has_explicit_task_cmd and parsed.intent in ("customer_update", "create_report", "general_question", "retrieve_information", "schedule_activity"):
                    clauses = self._split_planned_clauses(core_text)
                    quoted_title = re.search(r'with\s+the\s+title\s+["\']([^"\']+)["\']', core_text, flags=re.I)
                    if quoted_title:
                        parsed.intent = "create_task"
                        parsed.follow_up_actions = [quoted_title.group(1).strip()]
                        parsed.deadlines = self._extract_deadlines(core_text)
                        parsed.missing_information = []
                    elif clauses:
                        parsed.intent = "create_task"
                        parsed.follow_up_actions = [c for c, _ in clauses]
                        parsed.deadlines = [dl for _, dl in clauses if dl] or self._extract_deadlines(core_text)
                        parsed.missing_information = []

                # Preserve timed clauses for multi-item daily schedules if LLM stripped times from follow_up_actions
                if parsed.intent == "create_task" and len(parsed.follow_up_actions) >= 2:
                    clauses = self._split_planned_clauses(core_text)
                    if len(clauses) >= 2 and any(dl for _, dl in clauses):
                        parsed.follow_up_actions = [c for c, _ in clauses]
                        parsed.deadlines = [dl for _, dl in clauses if dl]

                return parsed
            except Exception as exc:
                logger.warning("LLM extraction failed Pydantic validation: %s", exc)

        return self._deterministic_extract(normalized_transcript, known_customers, active_customer_name)

    def _strip_conversational_prefix(self, text: str) -> str:
        """Remove greetings and ASR wake-word variants (e.g. 'good morning sitescribe')."""
        cleaned = text.strip()
        prefix_pat = (
            r"^(?:(?:hey|hi|hello|okay|ok|well|so|good\s+(?:morning|afternoon|evening))\s*,?\s*)*"
            r"(?:(?:sitescribe|site\s*scribe|side\s*scribe|side\s*scrap|side\s*script|sitescrib|subscribe)\s*[,.]?\s*)*"
        )
        stripped = re.sub(prefix_pat, "", cleaned, flags=re.I).strip()
        return stripped or cleaned

    def is_clear_workspace_request(self, transcript: str) -> bool:
        """Detect explicit requests to wipe all records and start a fresh day."""
        core_lower = self._strip_conversational_prefix(self._normalize_asr_text(transcript.strip())).lower()
        if re.search(
            r"\b(?:clear|wipe|reset|delete|erase)\s+(?:everything|all(?:\s+(?:the|my|our))?(?:\s+(?:data|records|history|workspace|day))?)\b",
            core_lower,
        ) and not re.search(r"\b(?:task|report|activity|meeting|customer)\s+(?:for|about|with|named)\b", core_lower):
            return True
        if re.search(
            r"\b(?:start\s+(?:a\s+)?(?:new\s+)?fresh\s+day|start\s+fresh|start\s+over\s+fresh|new\s+fresh\s+day)\b",
            core_lower,
        ):
            return True
        return False

    def _normalize_asr_text(self, text: str) -> str:
        """Normalize common speech-to-text phrasing quirks without inventing numbers or facts."""
        out = text
        replacements = (
            (r"\ba\s+b\s+c\b", "ABC"),
            (r"\bx\s+y\s+z\b", "XYZ"),
            (r"\bp\s+q\s+r\b", "PQR"),
            (r"\babc\b", "ABC"),
            (r"\bxyz\b", "XYZ"),
            (r"\bpqr\b", "PQR"),
            (r"\bpick\s+you\s+are\b", "PQR"),
            (r"\bindustr(?:y|ies)\s+se\b", "Industries"),
            (r"\bfree\s+on\s+board(?:ing)?\b", "free onboarding"),
            (r"\bammonstration\b", "demonstration"),
            (r"\bxyzo\b", "XYZ"),
            (r"\bi\s+visit\s+to\b", "I visited"),
            (r"\b(?:there|the)\s+interested\b", "they are interested"),
            (r"\bthe\s+like\b", "they liked"),
            (r"\bthe\s+want\s+to\b", "they want to"),
            (r"\bthe\s+want\b", "they want"),
            (r"\bthe\s+wanted\b", "they wanted"),
            (r"\bsummarise\b", "summarize"),
            (r"\bsummarising\b", "summarizing"),
            (r"\bbefore\s+decided\b", "before deciding"),
        )
        for pat, repl in replacements:
            out = re.sub(pat, repl, out, flags=re.I)
        return out

    def _split_planned_clauses(self, text: str) -> list[tuple[str, str | None]]:
        """Split a multi-item spoken plan into individual (item_text, time_phrase) pairs without breaking comma-separated feature lists."""
        norm = re.sub(r"\b([ap])\.m\.?", r"\1m", text, flags=re.I)
        # First split on sentence boundaries and explicit new-action connectors ("Also create a task...", "I also need to...")
        sentences = re.split(
            r"(?<=[.!?])\s+|\s+(?:also\s*,?\s*|and\s+also\s*,?\s*)(?=(?:create|add|schedule|book|plan|prepare|send|call|visit|meet|i\s+(?:have|need|want)\s+to)\b)|(?<=\b(?:am|pm))\s+(?=(?:i\s+(?:also\s+)?(?:have|need)|visit|meet|call|email|send|prepare|schedule|also)\b)",
            norm,
            flags=re.I,
        )
        raw_parts: list[str] = []
        for sent in sentences:
            s = sent.strip()
            if not s:
                continue
            # Only split on commas when multiple clauses each have their own schedule verb/time (daily list pattern)
            comma_chunks = [c.strip() for c in re.split(r"\s*,\s*|\s+\band\b\s+(?=(?:i\s+(?:also\s+)?(?:have\s+to|need\s+to)|visit|meet|call|email|send|prepare|schedule)\b)", s, flags=re.I) if c.strip()]
            has_multi_timed = sum(1 for c in comma_chunks if self._extract_deadlines(c)) >= 2
            if has_multi_timed and "covering " not in s.lower():
                raw_parts.extend(comma_chunks)
            else:
                raw_parts.append(s)

        items: list[tuple[str, str | None]] = []
        for part in raw_parts:
            p = part.strip(" .,;")
            if not p:
                continue
            p = re.sub(
                r"^(?:yes|yeah|yep|sure|ok|okay|alright|now)\s*,?\s*",
                "",
                p,
                flags=re.I,
            ).strip()
            p = re.sub(
                r"^(?:also\s*,?\s*)?(?:please\s+)?(?:create|add|set)\s+(?:a\s+|an\s+|the\s+|this\s+|it\s+)?(?:now\s+)?(?:task\s+(?:for\s+me\s+)?(?:to\s+)?|with\s+the\s+title\s+)",
                "",
                p,
                flags=re.I,
            ).strip()
            p = re.sub(
                r"^(?:i\s+(?:also\s+)?(?:have\s+to|need\s+to|want\s+to|plan\s+to)|also\s+need\s+to)\s+",
                "",
                p,
                flags=re.I,
            ).strip(" .,;\"'")
            p = re.sub(r"\bis\s+(at\s+\d)", r"\1", p, flags=re.I)
            if len(p.split()) < 2:
                continue
            dl = self._extract_deadlines(p)
            items.append((p, dl[0] if dl else None))
        return items

    def _deterministic_extract(
        self,
        transcript: str,
        known_customers: list[str],
        active_customer_name: str | None,
    ) -> UtteranceExtraction:
        text = self._normalize_asr_text(transcript.strip())
        core_text = self._strip_conversational_prefix(text)
        # Strip leading "Yes, " / "Yes yes" / "No, " for affirmative/negative follow-ups
        no_yes_text = re.sub(
            r"^(?:yes|yeah|yep|yup|sure|ok|okay|no|nope)(?:[\s,]+(?:yes|yeah|yep|yup|sure|ok|okay|no|nope))*[\s,]*",
            "",
            core_text,
            flags=re.I,
        ).strip()
        lower = text.lower()
        core_lower = core_text.lower()
        no_yes_lower = no_yes_text.lower()

        # Pure affirmation / decline with no extra payload must never turn into a literal 'Yes' task/activity
        if not no_yes_text:
            intent_type = "general_question"
            summary_note = (
                "Declined previous suggestion."
                if re.match(r"^(?:no|nope|nah)\b", core_lower)
                else "Confirmed previous prompt."
            )
            return UtteranceExtraction(
                intent=intent_type,
                customer_name=active_customer_name,
                company_name=active_customer_name,
                interaction_summary=summary_note,
                confidence=0.9,
            )

        customer_name, company_name = self._detect_customer(core_text, known_customers, active_customer_name)

        # -1. Clear workspace / start a fresh day
        if self.is_clear_workspace_request(text):
            return UtteranceExtraction(
                intent="clear_workspace",
                interaction_summary="Requested to clear all records and start a fresh day.",
                confidence=0.96,
            )

        # -0.5. Delete an individual company's report
        if re.search(r"\b(?:delete|remove|erase)\b.*\breports?\b", core_lower):
            cat, has_cat = self._detect_category(core_lower)
            # Detect company/customer even without active_customer fallback when user specifies a company or asks plainly
            del_customer, del_company = self._detect_customer(core_text, known_customers, None)
            if not del_customer:
                # Also match "delete report for Acme Corp" / "delete Acme Corp report" when company isn't yet in known_customers
                m_del_for = re.search(
                    r"\b(?:delete|remove|erase)\s+(?:the\s+)?(?:[a-z]+\s+)?reports?\s+(?:for|of|from)\s+([A-Za-z0-9&'.\-\s]+)$",
                    core_text,
                    flags=re.I,
                )
                if m_del_for:
                    del_customer = m_del_for.group(1).strip(" .,?!")
                    del_company = del_customer
            missing = [] if del_customer else ["customer name"]
            return UtteranceExtraction(
                intent="delete_report",
                customer_name=del_customer,
                company_name=del_company,
                report_category=cat if has_cat else None,
                interaction_summary=core_text,
                missing_information=missing,
                confidence=0.93 if del_customer else 0.72,
            )

        # 0. Explicit decline of follow-up suggestion (e.g. "no there are no task be added regarding XYZ")
        if re.match(r"^(?:no|nope)\b", core_lower) and any(
            w in core_lower for w in ("no task", "no tasks", "no follow", "nothing", "skip", "don't add", "do not add")
        ):
            return UtteranceExtraction(
                intent="general_question",
                customer_name=customer_name,
                company_name=company_name,
                interaction_summary="Declined creating a follow-up task.",
                confidence=0.92,
            )

        # 1. End of day summary
        if any(
            kw in lower
            for kw in (
                "end of day summary",
                "daily summary",
                "summarize my day",
                "summarize the day",
                "summarize yesterday",
                "summary of my day",
                "summary for today",
                "end-of-day",
                "daily briefing",
                "recap today",
                "recap yesterday",
            )
        ):
            return UtteranceExtraction(
                intent="end_of_day_summary",
                customer_name=customer_name,
                company_name=company_name,
                interaction_summary="Requested end-of-day summary.",
                deadlines=self._extract_deadlines(core_text),
                confidence=0.95,
            )

        # 2. Reschedule / Deadline update
        if any(
            kw in core_lower
            for kw in (
                "reschedule", "move the meeting", "move my call", "push back",
                "update deadline", "move the deadline", "extend deadline", "change deadline",
            )
        ):
            deadlines = self._extract_deadlines(core_text)
            missing = [] if deadlines else ["new date or time"]
            return UtteranceExtraction(
                intent="reschedule_activity",
                customer_name=customer_name,
                company_name=company_name,
                interaction_summary=no_yes_text,
                deadlines=deadlines,
                missing_information=missing,
                confidence=0.88,
            )

        # 3. Schedule activity (including "Yes, schedule it for tomorrow")
        if no_yes_lower.startswith(("schedule ", "book a ", "set up a meeting", "plan a ")) or (
            any(w in no_yes_lower for w in ("schedule a ", "book an ", "plan an "))
            and not no_yes_lower.startswith(("spoke ", "met ", "called "))
        ):
            deadlines = self._extract_deadlines(no_yes_text)
            missing = [] if deadlines else ["activity date or time"]
            return UtteranceExtraction(
                intent="schedule_activity",
                customer_name=customer_name,
                company_name=company_name,
                interaction_summary=no_yes_text,
                deadlines=deadlines,
                missing_information=missing,
                confidence=0.89,
            )

        # 4. Complete task (guarded against intentions like "I intended to..." or "I need to...")
        intention_guards = (
            "intended to", "meant to", "was going to", "going to",
            "need to", "have to", "want to", "plan to", "planning to",
            "forgot to", "didn't", "did not", "haven't", "have not",
        )
        has_intention_guard = any(g in core_lower for g in intention_guards)
        has_self_task_intention = bool(
            re.search(r"\b(?:i|we)\s+(?:also\s+)?(?:intended|meant|need|have|want|plan|forgot)\s+to\b", core_lower)
        )
        explicit_complete_trigger = (
            any(kw in core_lower for kw in ("mark ", "complete ", "completed ", "finished "))
            and any(w in core_lower for w in ("task", "done", "completed", "quote", "quotation", "call", "follow-up", "follow up", "packet", "docs"))
        )
        if explicit_complete_trigger and not has_intention_guard:
            return UtteranceExtraction(
                intent="complete_task",
                customer_name=customer_name,
                company_name=company_name,
                interaction_summary=core_text,
                confidence=0.90,
            )

        # 5. Question / Information retrieval
        question_starters = (
            "what ", "when ", "who ", "how ", "why ", "did ", "which ",
            "do i ", "have i ", "are there ", "is there ",
            "tell me ", "show me ", "find ", "retrieve ",
            "analyze ", "analyse ", "review ", "summarize ",
        )
        embedded_question = any(
            phrase in core_lower
            for phrase in (
                "what do i ", "what did i ", "what i did ", "what should i ",
                "what is ", "what's ", "what are ",
                "which customers", "what happened",
            )
        )
        if text.endswith("?") or core_lower.startswith(question_starters) or embedded_question:
            retrieval_topics = (
                "report", "customer", "customers", "interaction", "task", "tasks", "pipeline",
                "pricing", "quote", "discount", "objection", "competitor", "say", "said",
                "plan", "plans", "planned", "schedule", "scheduled", "upcoming",
                "pending", "overdue", "follow-up", "follow up", "commitments", "expecting",
                "meeting", "meetings", "next", "priority", "priorities", "happened",
            )
            intent = "retrieve_information" if (customer_name or any(w in core_lower for w in retrieval_topics)) else "general_question"
            return UtteranceExtraction(
                intent=intent,
                customer_name=customer_name,
                company_name=company_name,
                interaction_summary=core_text,
                confidence=0.91,
            )

        # 6. Explicit task creation or multi-item schedule + task plan
        has_explicit_task_cmd = bool(
            re.search(
                r"\b(?:also\s*,?\s*)?(?:please\s+)?(?:create|add|make|set)\s+(?:a\s+|an\s+|the\s+|this\s+|it\s+)?(?:now\s+)?(?:(?:new|pending|preparation)\s+)?(?:task|reminder)\b"
                r"|\bcreate\s+it\s+(?:now\s+)?with\s+the\s+title\b",
                core_lower,
            )
        )
        is_followup_yes_task = re.match(r"^(?:yes|yeah|sure|alright)\b", core_lower) and any(
            w in no_yes_lower for w in ("remind me", "call ", "send ", "email ", "follow up", "follow-up", "prepare ", "schedule ")
        )
        if (
            has_explicit_task_cmd
            or no_yes_lower.startswith(("create a task", "create task", "add task", "add a task", "remind me"))
            or is_followup_yes_task
            or (
                has_self_task_intention
                and any(w in core_lower for w in ("task", "send ", "call ", "email ", "visit ", "meet ", "prepare ", "follow up", "follow-up"))
            )
        ):
            quoted_title = re.search(r'with\s+the\s+title\s+["\']([^"\']+)["\']', core_text, flags=re.I)
            if quoted_title:
                actions = [quoted_title.group(1).strip()]
                deadlines = self._extract_deadlines(core_text)
            else:
                planned_clauses = self._split_planned_clauses(no_yes_text)
                if len(planned_clauses) >= 2:
                    actions = [item_text for item_text, _ in planned_clauses]
                    deadlines = [dl for _, dl in planned_clauses if dl]
                else:
                    cleaned_title = re.sub(
                        r"^(?:(?:please\s+)?(?:create|add|set)\s+(?:a\s+|an\s+)?task\s+(?:for\s+me\s+)?(?:to\s+)?|remind me to|i intended to|i meant to|i need to|i have to|i plan to|i forgot to)\s+",
                        "",
                        no_yes_text,
                        flags=re.I,
                    ).strip()
                    actions = [cleaned_title]
                    deadlines = self._extract_deadlines(no_yes_text)

            return UtteranceExtraction(
                intent="create_task",
                customer_name=customer_name,
                company_name=company_name,
                interaction_summary=no_yes_text,
                follow_up_actions=actions,
                deadlines=deadlines,
                confidence=0.89,
            )

        # 7. Report creation / Customer update
        is_explicit_create = core_lower.startswith(("create a new report", "create report", "new report", "start a report"))
        intent = "create_report" if is_explicit_create else "customer_update"
        category, has_explicit_category = self._detect_category(core_lower)

        facts = self._extract_clean_sales_facts(no_yes_text, customer_name)
        deadlines = self._extract_deadlines(no_yes_text)

        missing: list[str] = []
        if not customer_name and not company_name:
            missing.append("customer name")
        if len(core_text.split()) < 4:
            missing.append("interaction details or update summary")

        # Build concise synthesized summary (never just echoing raw ASR filler)
        synthesized_note = self._build_concise_interaction_summary(
            customer_name=customer_name or "Customer",
            facts=facts,
            deadlines=deadlines,
            fallback_text=no_yes_text,
        )

        return UtteranceExtraction(
            intent=intent,
            customer_name=customer_name,
            company_name=company_name,
            report_category=category if has_explicit_category else None,
            interaction_summary=synthesized_note,
            customer_requirements=facts["requirements"],
            objections=facts["objections"],
            competitor_mentions=facts["competitors"],
            buying_signals=facts["buying_signals"],
            commitments=facts["commitments"],
            follow_up_actions=facts["follow_ups"],
            deadlines=deadlines,
            missing_information=missing,
            confidence=0.88 if customer_name else 0.68,
        )

    def _extract_clean_sales_facts(self, text: str, customer_name: str | None) -> dict[str, list[str]]:
        """Extract clean, normalized phrases instead of raw spoken run-on sentences."""
        lower = text.lower()
        requirements: list[str] = []
        objections: list[str] = []
        competitors: list[str] = []
        buying_signals: list[str] = []
        commitments: list[str] = []
        follow_ups: list[str] = []

        # Products / packages
        pkg_match = re.search(r"\b(premium enterprise software|premium enterprise package|enterprise software|basic package|product demonstration|product demo)\b", lower)
        if pkg_match:
            buying_signals.append(f"Interested in {pkg_match.group(1)}")

        # Discounts & pricing requests
        disc_match = re.search(r"\b(\d{1,2}\s*(?:%|percent)\s+discount)\b", lower)
        if disc_match:
            requirements.append(f"Requested {disc_match.group(1).replace(' percent', '%')}")

        # Free onboarding / integrations / timelines / technical discussions
        if "free onboarding" in lower:
            requirements.append("Requested free onboarding with discounted package")
        if "low-stock alerts" in lower or "low stock alerts" in lower:
            requirements.append("Automated low-stock alerts")
        if "billing system" in lower:
            requirements.append("Integration with existing billing system")
        if "sap integration" in lower:
            requirements.append("SAP integration support")
        if "implementation timeline" in lower:
            requirements.append("Clarify implementation timeline")
        if "technical discussion" in lower:
            follow_ups.append(
                f"Arrange technical discussion with {customer_name}" if customer_name else "Arrange technical discussion"
            )
        seat_match = re.search(r"\b(\d+\s+seats)\b", lower)
        if seat_match:
            requirements.append(f"Needs {seat_match.group(1)}")

        # Objections
        if any(w in lower for w in ("price is too high", "too expensive", "pricing is too high", "cost is too high")):
            objections.append("Considers price too high")
        elif any(w in lower for w in ("concern", "worried", "blocker", "objection", "security", "soc2", "hipaa", "sso")):
            for sent in re.split(r"(?<=[.!?])\s+", text):
                if any(w in sent.lower() for w in ("concern", "worried", "blocker", "objection", "security", "soc2", "hipaa", "sso")):
                    objections.append(sent.strip())

        # Competitors
        if any(w in lower for w in ("competitor", "fieldcraft", "alternative")):
            for sent in re.split(r"(?<=[.!?])\s+", text):
                if any(w in sent.lower() for w in ("competitor", "fieldcraft", "alternative")):
                    competitors.append(sent.strip())

        # Buying signals
        if any(w in lower for w in ("approved", "ready to", "sign-off", "commit", "expansion", "budget", "might proceed", "liked our")):
            if not buying_signals:
                for sent in re.split(r"(?<=[.!?])\s+", text):
                    if any(w in sent.lower() for w in ("approved", "ready to", "sign-off", "commit", "expansion", "budget", "might proceed", "liked our")):
                        if "might proceed" in sent.lower() and "free onboarding" in lower:
                            buying_signals.append("Willing to proceed if free onboarding is included")
                        else:
                            buying_signals.append(sent.strip())
            elif "might proceed" in lower:
                buying_signals.append("Willing to proceed if free onboarding is included")

        # Commitments (explicitly made by salesperson)
        for sent in re.split(r"(?<=[.!?])\s+", text):
            if any(w in sent.lower() for w in ("promised", "agreed to", "we will", "i will", "committed")):
                commitments.append(sent.strip())

        # Follow-ups
        if not follow_ups:
            for sent in re.split(r"(?<=[.!?])\s+", text):
                if any(w in sent.lower() for w in ("send ", "follow up", "follow-up", "schedule ", "prepare ", "share ")):
                    follow_ups.append(sent.strip())

        # Fallback requirement capture for general "want/need/require" statements
        if not requirements and any(w in lower for w in ("require", "need", "want to know", "want to understand")):
            for sent in re.split(r"(?<=[.!?])\s+", text):
                if any(w in sent.lower() for w in ("require", "need", "want to know", "want to understand")):
                    requirements.append(sent.strip())

        return {
            "requirements": list(dict.fromkeys(requirements)),
            "objections": list(dict.fromkeys(objections)),
            "competitors": list(dict.fromkeys(competitors)),
            "buying_signals": list(dict.fromkeys(buying_signals)),
            "commitments": list(dict.fromkeys(commitments)),
            "follow_ups": list(dict.fromkeys(follow_ups)),
        }

    def _build_concise_interaction_summary(
        self,
        customer_name: str,
        facts: dict[str, list[str]],
        deadlines: list[str],
        fallback_text: str,
    ) -> str:
        parts: list[str] = []
        if facts["buying_signals"]:
            parts.append("; ".join(facts["buying_signals"]))
        if facts["requirements"]:
            parts.append("Requirements: " + "; ".join(facts["requirements"]))
        if facts["objections"]:
            parts.append("Objections: " + "; ".join(facts["objections"]))
        if facts["competitors"]:
            parts.append("Competitors: " + "; ".join(facts["competitors"]))
        if facts["commitments"]:
            parts.append("Commitments: " + "; ".join(facts["commitments"]))
        if deadlines:
            parts.append("Decision/Timeline: " + ", ".join(deadlines))
        if parts:
            return f"{customer_name}: " + ". ".join(parts) + "."
        return fallback_text[:240]

    def _detect_customer(
        self,
        text: str,
        known_customers: list[str],
        active_customer_name: str | None,
    ) -> tuple[str | None, str | None]:
        lower = text.lower()
        for name in sorted(known_customers, key=len, reverse=True):
            if name.lower() in lower:
                return name, name

        company_suffixes = (
            r"(?:enterprises|technologies|technology|industries|systems|solutions|"
            r"logistics|health|manufacturing|energy|retail|financial|group|partners|"
            r"corp|inc|llc|ltd|robotics|bio|aerospace|freight|foods|ventures|cloud)"
        )
        lead_verbs = (
            r"(?:met\s+with|spoke\s+(?:with|to)|talked\s+(?:with|to)|"
            r"visited|visit|met|meet|called|call|emailed|email|contacted|saw|"
            r"at|from|with|for|about|on|did)"
        )
        patterns = (
            rf"\b{lead_verbs}\s+([A-Za-z0-9&']+(?:\s+[A-Za-z0-9&']+){{0,2}}\s+{company_suffixes})\b",
            rf"\b{lead_verbs}\s+([A-Z][A-Za-z0-9&']+(?:\s+[A-Z][A-Za-z0-9&']+){{0,2}})",
            rf"^(?:the\s+)?([A-Za-z0-9&']+(?:\s+[A-Za-z0-9&']+){{0,2}}\s+{company_suffixes})\s+(?:said|asked|wants|requested|mentioned|needs|confirmed)\b",
            r"^([A-Z][A-Za-z0-9&']+(?:\s+[A-Z][A-Za-z0-9&']+){0,2})\s+(?:(?:also|just|still)\s+)?(?:asked|wants|requested|mentioned|said|needs|confirmed)\b",
        )
        stop = {
            "I", "We", "They", "Them", "Their", "He", "She", "It", "Our", "My",
            "Customer", "Client", "Today", "Tomorrow", "Monday", "Tuesday",
            "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Voice",
        }
        leading_noise = {"with", "to", "at", "from", "for", "about", "on", "a", "an", "the"}
        trailing_noise = {"their", "they", "them", "who", "that", "about", "and", "but", "at", "in", "on", "for"}
        for idx, pat in enumerate(patterns):
            flags = re.I if idx in (0, 2) else 0
            m = re.search(pat, text, flags=flags)
            if m:
                words = m.group(1).strip().split()
                while words and words[0].lower() in leading_noise:
                    words.pop(0)
                while words and words[-1].lower() in trailing_noise:
                    words.pop()
                cand = " ".join(words)
                if cand and cand not in stop and cand.lower() not in {"today", "tomorrow", "a meeting", "a call"}:
                    return cand, cand

        if any(w in lower.split() for w in ("them", "they", "their", "it")) and active_customer_name:
            return active_customer_name, active_customer_name
        return None, None

    def _detect_category(self, lower: str) -> tuple[ReportCategoryLiteral, bool]:
        best_cat: ReportCategoryLiteral = "Visit Summary"
        best_hits = 0
        for category, kws in CATEGORY_RULES:
            hits = sum(1 for kw in kws if kw in lower)
            if hits > best_hits:
                best_hits = hits
                best_cat = category
        return best_cat, best_hits > 0

    def _extract_deadlines(self, text: str) -> list[str]:
        norm = re.sub(r"\b([ap])\.m\.?", r"\1m", text, flags=re.I)
        pattern = (
            r"\b(?:by|before|on|until|at|this|next)?\s*"
            r"(?:"
            r"(?:today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
            r"end of (?:day|week)|next week|next month|"
            r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2})"
            r"(?:\s+at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)?"
            r"|"
            r"\d{1,2}(?::\d{2})?\s*(?:am|pm)"
            r")\b"
        )
        matches = [m.group(0).strip() for m in re.finditer(pattern, norm, flags=re.I)]
        deduped: list[str] = []
        for item in matches:
            if item and item.lower() not in {d.lower() for d in deduped}:
                deduped.append(item)
        return deduped

    def synthesize_report_summary(
        self,
        customer_name: str,
        category: str,
        existing_summary: str | None,
        existing_structured_data: dict[str, Any],
        extraction: UtteranceExtraction,
        original_transcript: str,
    ) -> dict[str, Any]:
        """Synthesize a clean, consolidated living customer report preserving all historical facts."""
        from app.services.report_consolidation import (
            build_consolidated_fallback_summary,
            merge_structured_data,
        )

        incoming_structured = {
            "requirements": extraction.customer_requirements,
            "objections": extraction.objections,
            "competitors": extraction.competitor_mentions,
            "buying_signals": extraction.buying_signals,
            "commitments": extraction.commitments,
            "follow_up_actions": extraction.follow_up_actions,
            "deadlines": extraction.deadlines,
        }
        merged_structured = merge_structured_data(existing_structured_data, incoming_structured)

        system_prompt = (
            "You maintain ONE consolidated living report per customer. "
            "Preserve ALL verified historical facts from existing_summary and existing_structured_data while seamlessly "
            "incorporating the new interaction. Write a concise, cohesive Overall Summary covering the customer's "
            "current situation, requirements, product/integration interests, objections, and sales progress. "
            "NEVER invent or assume missing details. "
            "Return JSON: {summary: string, report_change: string}."
        )
        user_prompt = json.dumps(
            {
                "customer_name": customer_name,
                "existing_summary": existing_summary,
                "merged_structured_data": merged_structured,
                "new_interaction_summary": extraction.interaction_summary,
                "original_transcript": original_transcript,
            }
        )
        live = self._call_live_json(system_prompt, user_prompt)
        if live and isinstance(live.get("summary"), str) and live["summary"].strip():
            return {
                "title": customer_name,
                "summary": live["summary"].strip(),
                "structured_data": merged_structured,
                "report_change": str(live.get("report_change") or "Updated consolidated customer report"),
            }

        # Deterministic backup synthesis preserving prior summary and merging new facts
        existing_list = [existing_summary.strip()] if existing_summary and existing_summary.strip() else []
        new_note = extraction.interaction_summary.strip() or original_transcript.strip()
        clauses: list[str] = []
        for s in existing_list:
            clauses.append(s if s.endswith((".", "!", "?")) else s + ".")
        if new_note:
            note_tokens = {w for w in re.findall(r"[a-z0-9]{4,}", new_note.lower())}
            prev_tokens = {w for c in clauses for w in re.findall(r"[a-z0-9]{4,}", c.lower())}
            if not clauses or len(note_tokens - prev_tokens) >= 2:
                clauses.append(new_note if new_note.endswith((".", "!", "?")) else new_note + ".")

        updated_summary = " ".join(clauses) if clauses else build_consolidated_fallback_summary(
            customer_name=customer_name,
            existing_summaries=existing_list,
            interactions=[],
            merged_structured=merged_structured,
        )

        report_change = (
            "Updated consolidated report summary and customer details from interaction"
            if existing_summary
            else "Created consolidated customer report"
        )
        return {
            "title": customer_name,
            "summary": updated_summary,
            "structured_data": merged_structured,
            "report_change": report_change,
        }

    def answer_grounded_question(self, question: str, evidence: list[dict[str, Any]]) -> str:
        """Answer retrieval/general questions strictly from retrieved database records."""
        if not evidence:
            return "I could not find any matching customer, report, interaction, or task records in SiteScribe."

        system_prompt = (
            "Answer the salesperson's question strictly using the provided database evidence records. "
            "Never invent facts, dates, or commitments not present in evidence. "
            "Return JSON: {answer: string}."
        )
        live = self._call_live_json(system_prompt, json.dumps({"question": question, "evidence": evidence}))
        if live and isinstance(live.get("answer"), str) and live["answer"].strip():
            return live["answer"].strip()

        lines = [f"[{item['type']}] {item['title']}: {item['excerpt']}" for item in evidence[:3]]
        return "Here is what is recorded in SiteScribe: " + " | ".join(lines)

    def compose_conversational_reply(
        self,
        user_utterance: str,
        action_result: dict[str, Any],
        recent_history: list[dict[str, Any]],
        grounding_context: dict[str, Any],
        fallback_reply: str,
    ) -> str:
        """Use the live LLM to compose a natural, context-aware reply grounded in DB facts, with automatic fallback."""
        if not self.live_enabled:
            return fallback_reply

        # Never rewrite a failed/unfulfilled action ('none') into a false claim of completion
        if action_result.get("action") == "none" and any(
            phrase in fallback_reply.lower()
            for phrase in ("could not find", "wasn't able", "unable to", "please specify", "no matching")
        ):
            return fallback_reply

        system_prompt = (
            "You are SiteScribe, a sharp, natural AI sales assistant talking with a salesperson in voice chat "
            "(similar to a natural Gemini conversation).\n"
            "Your job is to respond naturally and intelligently based ONLY on the verified database state and "
            "action outcome in grounding_context.\n\n"
            "STRICT RULES:\n"
            "1. NEVER invent customer names, dates, prices, tasks, meetings, or facts not in grounding_context. "
            "ONLY state that a task, reminder, or calendar event was created/scheduled if action_result.action is 'created_task' or 'scheduled_activity', "
            "and ONLY claim existing tasks or meetings exist if they appear in grounding_context.verified_database_state.open_tasks / upcoming_activities / todays_schedule (or fallback_facts). "
            "NEVER cite unexecuted requests from recent_history as saved tasks or scheduled meetings! Never claim a reminder was set when action_result.action is 'created_report', 'updated_report', or 'none'.\n"
            "2. DO NOT use preplanned, robotic, or repetitive templates:\n"
            "   - Read recent_history so you NEVER repeat a question you already asked or ask for something already provided.\n"
            "   - NEVER say 'kept the earlier interaction history', 'planned activity(ies)', or 'task(s)'.\n"
            "   - NEVER reflexively ask 'Would you like me to create a follow-up task?' if a relevant task/activity already exists in customer_open_tasks/customer_scheduled_activities or if the user just declined.\n"
            "3. Analyze customer_reports when present:\n"
            "   - Surface real insights from the customer's report (requirements, objections, buying signals, risks, timeline).\n"
            "   - If an important sales detail is genuinely missing from the report (e.g., decision date, technical next step, budget/discount constraint, or unresolved objection), ask ONE natural, specific question tailored to that deal.\n"
            "   - If the user asked you to analyze a report, give a crisp analysis and suggest 1-2 smart next questions or actions grounded in that report.\n"
            "4. Keep replies concise, warm, and natural for spoken voice (usually 1-4 sentences, no markdown bullets or formatting).\n"
            "5. Return ONLY valid JSON: {\"reply\": \"...\"}."
        )
        user_prompt = json.dumps(
            {
                "user_utterance": user_utterance,
                "action_result": action_result,
                "recent_history": recent_history,
                "grounding_context": grounding_context,
            }
        )
        live = self._call_live_json(system_prompt, user_prompt)
        if live and isinstance(live.get("reply"), str) and live["reply"].strip():
            return live["reply"].strip()
        return fallback_reply
