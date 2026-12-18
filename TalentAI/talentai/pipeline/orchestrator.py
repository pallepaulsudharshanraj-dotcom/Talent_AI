"""Event-driven resume processing orchestrator connecting extraction, NLP, scoring, and persistence."""

from dataclasses import dataclass
from pathlib import Path
import sqlite3
import time
from typing import Any, Dict, List
import uuid

from talentai.db import log_activity, save_pipeline_events, save_resume_record, utc_now_iso
from talentai.pipeline.events import EventBus, PipelineEvent
from talentai.pipeline.extractor import ExtractionResult, extract_text
from talentai.pipeline.nlp_parser import ParsedProfile, parse_resume_text
from talentai.pipeline.scorer import ScoreBreakdown, score_resume


@dataclass
class PipelineRunResult:
    """Complete result returned after an uploaded resume completes the pipeline."""

    resume_id: int
    correlation_id: str
    extraction: ExtractionResult
    profile: ParsedProfile
    scores: ScoreBreakdown
    events: List[PipelineEvent]
    total_duration_ms: float


class TalentPipelineOrchestrator:
    """Wires event handlers onto an EventBus to process uploaded resumes end-to-end."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def process_resume(
        self,
        *,
        user_id: int,
        original_filename: str,
        stored_filename: str,
        file_path: str | Path,
    ) -> PipelineRunResult:
        """Emit resume.uploaded and run extraction -> NLP -> scoring -> persistence -> logging."""
        bus = EventBus()
        correlation_id = str(uuid.uuid4())
        pipeline_start = time.perf_counter()

        state: Dict[str, Any] = {
            "user_id": user_id,
            "original_filename": original_filename,
            "stored_filename": stored_filename,
            "file_path": str(file_path),
            "extraction": None,
            "profile": None,
            "scores": None,
            "resume_id": None,
        }

        def on_resume_uploaded(event: PipelineEvent, event_bus: EventBus) -> None:
            t0 = time.perf_counter()
            extraction = extract_text(event.payload["file_path"])
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            state["extraction"] = extraction

            event_bus.publish(
                PipelineEvent(
                    event_type="text.extracted",
                    correlation_id=correlation_id,
                    stage="Text Extraction",
                    duration_ms=elapsed_ms,
                    payload={
                        "file_format": extraction.file_format,
                        "page_count": extraction.page_count,
                        "word_count": extraction.word_count,
                        "warnings": extraction.warnings,
                    },
                )
            )

        def on_text_extracted(_event: PipelineEvent, event_bus: EventBus) -> None:
            t0 = time.perf_counter()
            extraction: ExtractionResult = state["extraction"]
            profile = parse_resume_text(extraction.text)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            state["profile"] = profile

            event_bus.publish(
                PipelineEvent(
                    event_type="profile.parsed",
                    correlation_id=correlation_id,
                    stage="Regex NLP Parsing",
                    duration_ms=elapsed_ms,
                    payload={
                        "candidate_name": profile.candidate_name,
                        "email_found": bool(profile.email),
                        "phone_found": bool(profile.phone),
                        "skills_count": len(profile.skills),
                        "skills": profile.skills,
                    },
                )
            )

        def on_profile_parsed(_event: PipelineEvent, event_bus: EventBus) -> None:
            t0 = time.perf_counter()
            extraction: ExtractionResult = state["extraction"]
            profile: ParsedProfile = state["profile"]
            scores = score_resume(extraction.text, extraction.word_count, profile)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            state["scores"] = scores

            event_bus.publish(
                PipelineEvent(
                    event_type="resume.scored",
                    correlation_id=correlation_id,
                    stage="Multi-Dimensional Scoring",
                    duration_ms=elapsed_ms,
                    payload={
                        "overall_score": scores.overall_score,
                        "impact_score": scores.impact_score,
                        "brevity_score": scores.brevity_score,
                        "style_score": scores.style_score,
                        "soft_skills_score": scores.soft_skills_score,
                    },
                )
            )

        def on_resume_scored(_event: PipelineEvent, event_bus: EventBus) -> None:
            t0 = time.perf_counter()
            extraction: ExtractionResult = state["extraction"]
            profile: ParsedProfile = state["profile"]
            scores: ScoreBreakdown = state["scores"]
            total_ms = round((time.perf_counter() - pipeline_start) * 1000.0, 2)

            resume_id = save_resume_record(
                self.conn,
                {
                    "user_id": user_id,
                    "original_filename": original_filename,
                    "stored_filename": stored_filename,
                    "file_format": extraction.file_format,
                    "page_count": extraction.page_count,
                    "word_count": extraction.word_count,
                    "raw_text": extraction.text,
                    "candidate_name": profile.candidate_name,
                    "candidate_email": profile.email,
                    "candidate_phone": profile.phone,
                    "skills": profile.skills,
                    "soft_skills": scores.soft_skills_found,
                    "sections": profile.sections_found,
                    "impact_score": scores.impact_score,
                    "brevity_score": scores.brevity_score,
                    "style_score": scores.style_score,
                    "soft_skills_score": scores.soft_skills_score,
                    "overall_score": scores.overall_score,
                    "feedback": scores.feedback,
                    "status": "completed",
                    "processing_ms": total_ms,
                    "created_at": utc_now_iso(),
                },
            )
            state["resume_id"] = resume_id

            persist_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            event_bus.publish(
                PipelineEvent(
                    event_type="pipeline.completed",
                    correlation_id=correlation_id,
                    stage="Persistence & Activity Logging",
                    duration_ms=persist_ms,
                    payload={"resume_id": resume_id, "overall_score": scores.overall_score},
                )
            )

        bus.subscribe("resume.uploaded", on_resume_uploaded)
        bus.subscribe("text.extracted", on_text_extracted)
        bus.subscribe("profile.parsed", on_profile_parsed)
        bus.subscribe("resume.scored", on_resume_scored)

        try:
            bus.publish(
                PipelineEvent(
                    event_type="resume.uploaded",
                    correlation_id=correlation_id,
                    stage="Upload Ingestion",
                    duration_ms=0.0,
                    payload={
                        "original_filename": original_filename,
                        "file_path": str(file_path),
                    },
                )
            )
        except Exception as exc:
            bus.publish(
                PipelineEvent(
                    event_type="pipeline.failed",
                    correlation_id=correlation_id,
                    stage="Pipeline Error",
                    status="failed",
                    duration_ms=round((time.perf_counter() - pipeline_start) * 1000.0, 2),
                    payload={"error": str(exc)},
                )
            )
            save_pipeline_events(
                self.conn,
                None,
                [
                    {
                        "correlation_id": ev.correlation_id,
                        "event_type": ev.event_type,
                        "stage": ev.stage,
                        "status": ev.status,
                        "duration_ms": ev.duration_ms,
                        "details": ev.payload,
                        "timestamp": ev.timestamp,
                    }
                    for ev in bus.event_history
                ],
            )
            log_activity(
                self.conn,
                user_id=user_id,
                action="PIPELINE_FAILED",
                resource_type="resume",
                details=f"{original_filename}: {exc}",
            )
            raise

        total_duration_ms = round((time.perf_counter() - pipeline_start) * 1000.0, 2)
        resume_id = state["resume_id"]

        save_pipeline_events(
            self.conn,
            resume_id,
            [
                {
                    "correlation_id": ev.correlation_id,
                    "event_type": ev.event_type,
                    "stage": ev.stage,
                    "status": ev.status,
                    "duration_ms": ev.duration_ms,
                    "details": ev.payload,
                    "timestamp": ev.timestamp,
                }
                for ev in bus.event_history
            ],
        )
        log_activity(
            self.conn,
            user_id=user_id,
            action="RESUME_PROCESSED",
            resource_type="resume",
            resource_id=resume_id,
            details=(
                f"Processed {original_filename} for {state['profile'].candidate_name} "
                f"(score={state['scores'].overall_score}, {total_duration_ms} ms)"
            ),
        )

        return PipelineRunResult(
            resume_id=resume_id,
            correlation_id=correlation_id,
            extraction=state["extraction"],
            profile=state["profile"],
            scores=state["scores"],
            events=bus.event_history,
            total_duration_ms=total_duration_ms,
        )
