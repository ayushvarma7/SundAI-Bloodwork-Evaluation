import type { EvaluationRunSummary } from "../api/types";
import { Badge } from "./Badge";

export function RunStatusBadge({ status }: { status: EvaluationRunSummary["status"] }) {
  if (status === "running")
    return (
      <Badge color="blue">
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-blue-600" /> running
      </Badge>
    );
  const color = status === "done" ? "green" : status === "error" ? "red" : "slate";
  return <Badge color={color}>{status}</Badge>;
}
