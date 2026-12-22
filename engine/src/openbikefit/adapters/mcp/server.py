"""MCP server: lets an AI agent hold a bike-fitting consultation on the rider's own data.

Privacy rule (the user's): no video, frame, image or file path ever leaves through this
server. Agents get numbers (angles, reliability), the questionnaire and the engine's advice.
The tests enforce it (tests/integration/test_mcp.py).
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from openbikefit import __version__
from openbikefit.adapters.api import convert as cv
from openbikefit.adapters.api import schemas as s
from openbikefit.adapters.mcp import knowledge
from openbikefit.application.use_cases.bikes import BikeCatalog
from openbikefit.application.use_cases.fit_advice import FitAdvisor
from openbikefit.application.use_cases.sessions import SessionQueries
from openbikefit.domain.errors import DomainError, NotFoundError
from openbikefit.domain.fit import Profile

SERVER_NAME = "openbikefit"
DEFAULT_PROFILE = "road-endurance"

# Fields of the API's session description that an agent does not need: indices into the
# recording and internal ids. Nothing here points to the video either.
DETAIL_EXCLUDE: dict[str, Any] = {
    "captures": {"__all__": {"track_id": True, "analysis": {"bdc_indices": True}}},
}

INSTRUCTIONS = """\
OpenBikeFit measures a cyclist's position from video, on the rider's own computer. These tools \
give you the measurements (joint angles with their reliability), the rider's symptom \
questionnaire, the fitting approaches and the engine's advice. You never get the video.

Hold the consultation like a careful human bike fitter, in the rider's language:
1. Find the session (list_sessions; the newest by default) and read it (get_session). The \
interface calls a session an "analysis"; one without a title is shown as "Analyse <local date \
and time>". Say how reliable the measurement is. If can_recommend is false, say the video \
must be redone (framing, light, a full minute of steady pedalling) before any saddle advice.
2. Ask about the goal and map it to an approach (list_approaches): comfort -> "comfort", \
sporty / racing -> "road-performance", long rides / endurance -> "road-endurance", \
time trial / triathlon -> "aero-tt". Explain the approach in one or two sentences.
3. Ask about the discomfort: red flags first (numbness that stays, night pain, swelling, \
pain after a fall...), then where, which side, how strong (0-10), after how long on the \
bike, what makes it worse, since how many weeks, and recent changes (shoes, cleats, saddle, \
training volume). Save the answers with save_symptoms.
4. Call get_advice with the chosen approach. Explain each hypothesis with its evidence level \
(S study, CR clinical review, PL practitioner lore) and whether the measurement supports it, \
finds it normal, contradicts it, or cannot check it (and which view would).
5. Propose ONE change first (the plan step with now=true), with its size in mm or degrees, \
then the next ones in order. Ask the rider to ride 1-2 weeks and film again with the same \
bike, then note the changed setting on the new analysis in OpenBikeFit. get_bike_history \
compares each analysis with the bike's previous one of the same side and fit profile: the \
settings changed and the effect on the angles. Settings are carried over from one analysis to \
the next, so an empty adjustment means no change was noted, not that none was made: ask.

Rules you must keep:
- This is help to fine-tune a bike position, not medical advice. Never diagnose.
- If advice.referral is true (a red flag), give no position advice: send the rider to a \
health professional. If advice.consult is true, suggest seeing one alongside the fit.
- Never advise a change the measurement contradicts, and never invent target ranges: \
use the approach's ranges and read_knowledge("rules").
- Saddle height moves by at most 10 mm per session.
- Cite the literature with read_knowledge("literature") when the rider asks why.
"""


@dataclass(frozen=True, slots=True)
class Consultation:
    """What the server reads and writes; assembled by the composition root."""

    sessions: SessionQueries
    advisor: FitAdvisor
    bikes: BikeCatalog
    profiles: Callable[[], list[Profile]]
    literature: str


@contextmanager
def _as_tool_errors() -> Generator[None]:
    """Domain errors become tool errors the agent can read and act on."""
    try:
        yield
    except NotFoundError as e:
        raise ToolError(f"not found: {e}") from e
    except DomainError as e:
        raise ToolError(str(e)) from e


def _session_id(c: Consultation, session_id: str | None) -> str:
    if session_id:
        return session_id
    sessions = c.sessions.list()
    if not sessions:
        raise ToolError("no session yet: record or import a video in OpenBikeFit first")
    return sessions[0].id


def _bike_id(c: Consultation, bike_id: str | None) -> str:
    if bike_id:
        return bike_id
    for session in c.sessions.list():
        if session.bike_id is not None:
            return session.bike_id
    raise ToolError("no analysis is linked to a bike yet: choose the bike in OpenBikeFit")


def create_server(c: Consultation) -> MCPServer:
    server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS, version=__version__)
    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    @server.tool(annotations=read_only)
    def list_sessions() -> list[dict[str, Any]]:
        """Measured sessions (analyses), newest first: date, title (null: shown as "Analyse
        <date>"), bike, bike settings (mm, deg), views filmed, quality,
        whether the measurement allows advice, knee angle at the bottom of the stroke, and
        whether the rider has answered the symptom questionnaire."""
        with _as_tool_errors():
            out: list[dict[str, Any]] = []
            for d in c.sessions.details():
                item = cv.list_item(d).model_dump(mode="json")
                item["has_symptoms"] = bool(c.advisor.report(d.session.id).symptoms)
                out.append(item)
            return out

    @server.tool(annotations=read_only)
    def get_session(session_id: str | None = None) -> dict[str, Any]:
        """One session in full (the newest when session_id is omitted): for each filmed view
        and side, every joint angle (median and spread, degrees), the quality and its
        reasons, findings and the analysis's own recommendations (saddle change in mm when
        calibrated), the title, bike and bike settings recorded, the comparison with the bike's
        previous analysis, and the left-right asymmetry."""
        with _as_tool_errors():
            sid = _session_id(c, session_id)
            detail = cv.detail_out(c.sessions.detail(sid), c.bikes.comparison(sid))
            return detail.model_dump(mode="json", exclude=DETAIL_EXCLUDE)

    @server.tool(annotations=read_only)
    def list_approaches() -> list[dict[str, Any]]:
        """The fitting approaches (schools of thought) the engine can apply: philosophy,
        evidence level, whether its ranges are dynamic or converted from static, the order in
        which it works through feet / saddle / cockpit / cranks / riding, the views it needs,
        and its target ranges with their sources."""
        return [cv.profile_out(p).model_dump(mode="json") for p in c.profiles()]

    @server.tool(annotations=read_only)
    def get_symptoms(session_id: str | None = None) -> dict[str, Any]:
        """The rider's saved questionnaire for a session (empty when not answered yet)."""
        with _as_tool_errors():
            report = c.advisor.report(_session_id(c, session_id))
            return cv.report_out(report).model_dump(mode="json")

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )
    def save_symptoms(report: s.SymptomReportIO, session_id: str | None = None) -> str:
        """Save the rider's answers for a session, replacing earlier ones. Ask about red
        flags first. Zones, triggers, red flags and recent changes take the listed codes;
        intensity is 0-10; side is left, right or both."""
        with _as_tool_errors():
            sid = _session_id(c, session_id)
            c.advisor.save(sid, cv.report_in(report))
            return f"saved for session {sid}"

    @server.tool(annotations=read_only)
    def get_advice(
        session_id: str | None = None, profile_id: str = DEFAULT_PROFILE
    ) -> dict[str, Any]:
        """The complete advice: the saved symptoms combined with the measurement, under one
        approach (profile_id from list_approaches). Gives referral (red flag: no position
        advice), consult (see a professional alongside), each hypothesis with its support and
        evidence level, the views that would check more, and the ordered plan with the one
        change to make now."""
        with _as_tool_errors():
            sid = _session_id(c, session_id)
            return cv.advice_out(sid, c.advisor.advise(sid, profile_id)).model_dump(mode="json")

    @server.tool(annotations=read_only)
    def get_bike_history(bike_id: str | None = None) -> dict[str, Any]:
        """Before / after: every analysis of one bike, oldest first (the bike of the newest
        analysis that has one when bike_id is omitted). Each is compared with the bike's
        previous analysis of the same side and fit profile: the settings changed (after -
        before, mm or degrees) and how the angles moved. An empty adjustment means no change
        was noted, not that none was made."""
        with _as_tool_errors():
            history = cv.bike_history_out(c.bikes.history(_bike_id(c, bike_id)))
            return history.model_dump(mode="json")  # numbers only: no indices, no paths

    @server.tool(annotations=read_only)
    def read_knowledge(topic: Literal["literature", "rules"]) -> str | dict[str, Any]:
        """The fitting knowledge the advice is built on. "literature": the synthesis of the
        scientific literature and the schools of thought, with references (French).
        "rules": symptom zones -> causes -> what the measurement must show, evidence levels,
        usual step sizes and thresholds."""
        return c.literature if topic == "literature" else knowledge.rules()

    @server.resource(
        "openbikefit://knowledge/literature",
        name="literature",
        description="Bike-fitting literature synthesis (French)",
        mime_type="text/markdown",
    )
    def literature() -> str:
        return c.literature

    @server.resource(
        "openbikefit://knowledge/rules",
        name="rules",
        description="Symptom -> cause -> measurement rules the advice applies",
        mime_type="application/json",
    )
    def rules() -> dict[str, Any]:
        return knowledge.rules()

    @server.prompt(title="Bike-fitting consultation")
    def fitting_consultation(goal: str = "", discomfort: str = "") -> str:
        """Start a consultation on the latest session, as a human bike fitter would."""
        parts = ["Hold a bike-fitting consultation on my latest OpenBikeFit session."]
        if goal:
            parts.append(f"My goal for this bike: {goal}.")
        if discomfort:
            parts.append(f"What bothers me: {discomfort}.")
        parts.append(
            "Read my data first, ask me the questions you need (red flags first), "
            "save my answers, then propose one change at a time."
        )
        return " ".join(parts)

    return server
