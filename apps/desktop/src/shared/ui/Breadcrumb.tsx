import { useTranslation } from "react-i18next";
import { Link } from "react-router";

/** "Analyse / En direct": back to the list from a sub-page. */
export function Breadcrumb({ here }: { here: string }) {
  const { t } = useTranslation();
  return (
    <nav className="breadcrumb muted" aria-label={t("analyses.breadcrumb")}>
      <Link to="/analyses">{t("analyses.title")}</Link> <span aria-hidden="true">/</span> {here}
    </nav>
  );
}
