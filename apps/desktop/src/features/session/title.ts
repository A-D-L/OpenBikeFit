// The title of an analysis: the rider's, or "Analyse <local date and time>" (issue #41).
import { useTranslation } from "react-i18next";

import { formatStamp } from "../../shared/format";

interface Titled {
  title: string | null;
  created_at: string;
}

/** A function giving the shown title of an analysis (the default one when untitled). */
export function useAnalysisTitle(): (session: Titled) => string {
  const { t } = useTranslation();
  return (session) =>
    session.title ?? t("analysis.defaultTitle", { date: formatStamp(session.created_at) });
}
