// Types generated from the engine's pydantic schemas (contracts/openapi.json).
// Regenerate with `pnpm gen:api` (or `just gen-contracts` from the repository root).
import type { components } from "./schema.gen";

type Schemas = components["schemas"];

export type AdviceOut = Schemas["AdviceOut"];
export type AnalysisOut = Schemas["AnalysisOut"];
export type ApproachOut = Schemas["ApproachOut"];
export type HypothesisOut = Schemas["HypothesisOut"];
export type PlanStepOut = Schemas["PlanStepOut"];
export type SymptomIO = Schemas["SymptomIO"];
export type SymptomReportIO = Schemas["SymptomReportIO"];
export type AnglesOut = Schemas["AnglesOut"];
export type BikeOut = Schemas["BikeOut"];
export type ProvenanceOut = Schemas["ProvenanceOut"];
export type SessionContextOut = Schemas["SessionContextOut"];
export type SessionListItem = Schemas["SessionListItem"];
export type DifferenceOut = Schemas["DifferenceOut"];
export type HistoryEntryOut = Schemas["HistoryEntryOut"];
export type PositionHistoryOut = Schemas["PositionHistoryOut"];
export type PositionIn = Schemas["PositionIn"];
export type PairingOut = Schemas["PairingOut"];
export type PlaybackOut = Schemas["PlaybackOut"];
export type PositionOut = Schemas["PositionOut"];
export type ReanalyzeRequest = Schemas["ReanalyzeRequest"];
export type RevisionIn = Schemas["RevisionIn"];
export type RevisionOut = Schemas["RevisionOut"];
export type ScaleOut = Schemas["ScaleOut"];
export type ScaleRequest = Schemas["ScaleRequest"];
export type SessionExport = Schemas["SessionExport"];
export type SettingOut = Schemas["SettingOut"];
export type AnalyzeRequest = Schemas["AnalyzeRequest"];
export type CaptureOut = Schemas["CaptureOut"];
export type EventMessage = Schemas["EventMessage"];
export type FindingOut = Schemas["FindingOut"];
export type JobOut = Schemas["JobOut"];
export type LiveStartRequest = Schemas["LiveStartRequest"];
export type LiveStatusOut = Schemas["LiveStatusOut"];
export type LiveRecordRequest = Schemas["LiveRecordRequest"];
export type RecordingOut = Schemas["RecordingOut"];
export type LiveSummaryPayload = Schemas["LiveSummaryPayload"];
export type MetricOut = Schemas["MetricOut"];
export type ModelOut = Schemas["ModelOut"];
export type PreviewHeader = Schemas["PreviewHeader"];
export type Problem = Schemas["Problem"];
export type ProfileOut = Schemas["ProfileOut"];
export type QualityOut = Schemas["QualityOut"];
export type RecommendationOut = Schemas["RecommendationOut"];
export type SessionDetailOut = Schemas["SessionDetailOut"];
export type SessionSummary = Schemas["SessionSummary"];
export type StorageOut = Schemas["StorageOut"];
export type AgentOut = Schemas["AgentOut"];
export type TrackOut = Schemas["TrackOut"];
export type VersionInfo = Schemas["VersionInfo"];
export type VideoTicket = Schemas["VideoTicket"];

/** One keypoint as sent by the engine: [x, y, confidence]; x and y are null when missing. */
export type Keypoint = (number | null)[];
