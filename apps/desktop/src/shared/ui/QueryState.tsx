import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

/** Loading and error states of a query, then its data. */
export function QueryState<T>({
  query,
  children,
}: {
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
}) {
  const { t } = useTranslation();
  if (query.isPending) return <p className="muted">{t("common.loading")}</p>;
  if (query.isError) {
    return (
      <p className="error" role="alert">
        {t("common.error", { message: query.error.message })}
      </p>
    );
  }
  return <>{children(query.data)}</>;
}
