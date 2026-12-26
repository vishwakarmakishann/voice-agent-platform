"""Domain enums. Stored as VARCHAR with CHECK constraints (see db/models.py)."""

from __future__ import annotations

from enum import StrEnum


class MemberRole(StrEnum):
    """A user's role within one organization."""

    OWNER = "owner"  # everything, including granting and revoking the owner role
    ADMIN = "admin"  # manages members (except owners) and the organization's calls
    VIEWER = "viewer"  # read-only


class CallChannel(StrEnum):
    WEB = "web"
    SIP = "sip"
    OTHER = "other"


class CallStatus(StrEnum):
    PENDING = "pending"  # created by the API, agent has not joined yet
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    ABANDONED = "abandoned"  # never finalized (caller never joined, or the worker died)


class EndReason(StrEnum):
    CALLER_HANGUP = "caller_hangup"
    AGENT_HANGUP = "agent_hangup"
    ERROR = "error"
    SYSTEM_SHUTDOWN = "system_shutdown"
    ABANDONED = "abandoned"
    NO_AGENT = "no_agent"  # the caller left before any agent joined


class AnalysisStatus(StrEnum):
    NOT_REQUESTED = "not_requested"  # call still running
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"  # nothing to analyze (no user speech)


class TurnRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class Sentiment(StrEnum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"


class Satisfaction(StrEnum):
    SATISFIED = "satisfied"
    NEUTRAL = "neutral"
    DISSATISFIED = "dissatisfied"


class Resolution(StrEnum):
    RESOLVED = "resolved"
    PARTIALLY_RESOLVED = "partially_resolved"
    UNRESOLVED = "unresolved"


class AgentVersionStatus(StrEnum):
    DRAFT = "draft"  # editable; at most one per agent
    PUBLISHED = "published"  # immutable and numbered
