// Types generated from the engine's pydantic schemas (contracts/openapi.json).
// Regenerate with `pnpm gen:api` (or `just gen-contracts` from the repository root).
import type { components } from "./schema.gen";

type Schemas = components["schemas"];

export type AnalysisOut = Schemas["AnalysisOut"];
export type AnalyzeRequest = Schemas["AnalyzeRequest"];
export type CaptureOut = Schemas["CaptureOut"];
export type EventMessage = Schemas["EventMessage"];
export type FindingOut = Schemas["FindingOut"];
export type JobOut = Schemas["JobOut"];
export type LiveStartRequest = Schemas["LiveStartRequest"];
export type LiveStatusOut = Schemas["LiveStatusOut"];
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
export type TrackOut = Schemas["TrackOut"];
export type VersionInfo = Schemas["VersionInfo"];
export type VideoTicket = Schemas["VideoTicket"];

/** One keypoint as sent by the engine: [x, y, confidence]; x and y are null when missing. */
export type Keypoint = (number | null)[];
