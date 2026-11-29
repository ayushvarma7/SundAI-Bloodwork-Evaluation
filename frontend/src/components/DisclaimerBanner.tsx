import { DISCLAIMER } from "../lib/constants";

export function DisclaimerBanner() {
  return (
    <div className="border-t border-line bg-wash px-4 py-1.5 text-center text-xs text-body">
      {DISCLAIMER} Discuss every result with a licensed clinician.
    </div>
  );
}
