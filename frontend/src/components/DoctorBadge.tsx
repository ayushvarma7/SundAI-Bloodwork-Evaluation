export function DoctorBadge({ doctor }: { doctor: { name: string; color?: string } }) {
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: doctor.color ?? "#64748b" }} />
      <span className="font-medium">{doctor.name}</span>
    </span>
  );
}
