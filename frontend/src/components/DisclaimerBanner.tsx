import { DISCLAIMER } from "../lib/constants";

export function DisclaimerBanner() {
  return (
    <div className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-center text-xs text-amber-900 sm:text-sm">
      {DISCLAIMER} Discuss every result with a licensed clinician.
    </div>
  );
}
