"""Typed domain errors. Adapters translate them into API problems; nothing swallows them."""

from __future__ import annotations


class DomainError(Exception):
    """Base class for every error raised by the domain."""


class InvalidPoseError(DomainError):
    """A pose does not follow the canonical schema."""


class InvalidTrackError(DomainError):
    """A keypoint track is malformed (shapes, timestamps)."""


class CalibrationError(DomainError):
    """A calibration input is unusable (zero length, degenerate points)."""


class InsufficientDataError(DomainError):
    """Not enough reliable data to compute the requested measure."""


class NotFoundError(DomainError):
    """A requested entity does not exist."""


class ConflictError(DomainError):
    """The operation conflicts with the current state (for example an immutable track)."""


class UnavailableError(DomainError):
    """A capability is not configured or a service it needs cannot be reached."""


class StoppedError(DomainError):
    """A long computation was ended before its result, on purpose."""


class CancelledByRiderError(StoppedError):
    """The rider stopped the analysis: nothing of it is kept."""


class InvalidSettingsError(DomainError):
    """Bike settings or names that are invalid: unknown key, implausible value, bad length."""


class PhoneNotConnectedError(ConflictError):
    """The phone was asked for (live mode on the phone) while no phone is connected."""
