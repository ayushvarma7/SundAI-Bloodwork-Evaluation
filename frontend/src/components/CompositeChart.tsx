import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Doctor, LeaderboardRow } from "../api/types";

export function CompositeChart({ rows, doctors }: { rows: LeaderboardRow[]; doctors: Doctor[] }) {
  const data = [...rows]
    .sort((a, b) => b.composite - a.composite)
    .map((r) => ({
      name: r.name.split(" ")[0],
      full: r.name,
      composite: r.composite,
      color: doctors.find((d) => d.doctor_id === r.doctor_id)?.color ?? "#64748b",
    }));
  return (
    <div style={{ height: 220 }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
          <XAxis dataKey="name" tick={{ fontSize: 12 }} />
          <YAxis domain={[0, 1]} tick={{ fontSize: 12 }} />
          <Tooltip
            formatter={(v) => [Number(v).toFixed(2), "Composite"]}
            labelFormatter={(_, p) => (p?.[0]?.payload as { full?: string })?.full ?? ""}
          />
          <Bar dataKey="composite" radius={[4, 4, 0, 0]}>
            {data.map((d) => (
              <Cell key={d.full} fill={d.color} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
