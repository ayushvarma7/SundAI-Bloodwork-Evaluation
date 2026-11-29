import { useHealth } from "../api/hooks";
import { Badge } from "./Badge";

export function HealthPill() {
  const { data, isError, isLoading } = useHealth();
  if (isError) return <Badge color="red">Backend offline</Badge>;
  if (isLoading || !data) return <Badge>Checking…</Badge>;
  if (data.mock_llm) return <Badge color="amber">Mock LLM</Badge>;
  if (!data.index_ready) return <Badge color="amber">Building evidence index…</Badge>;
  return (
    <Badge color="green">
      {data.corpus_documents} papers · {data.model}
    </Badge>
  );
}
