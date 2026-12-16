import { AlertTriangle, CircleCheck, CircleSlash, ShieldAlert } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Tooltip } from "@/components/ui/tooltip";
import type { AnswerResponse } from "@/lib/types";

export function VerificationBadge({ verification }: { verification: AnswerResponse["verification"] }) {
  const { status, numbers_checked: checked, numbers_verified: verified } = verification;
  if (status === "not_applicable" || !checked) {
    return (
      <Tooltip content="No figures in this answer: statements are linked to the passages they come from.">
        <Badge variant="muted" tabIndex={0}>
          <CircleSlash /> No numbers to verify
        </Badge>
      </Tooltip>
    );
  }
  const explain = `${verified} of ${checked} numbers were found on the cited pages by a deterministic checker (not an LLM).`;
  if (status === "verified") {
    return (
      <Tooltip content={explain}>
        <Badge variant="success" tabIndex={0}>
          <CircleCheck /> {checked === 1 ? "Number verified" : `All ${checked} numbers verified`}
        </Badge>
      </Tooltip>
    );
  }
  const bad = checked - verified;
  return (
    <Tooltip content={explain}>
      <Badge variant={status === "partial" ? "warning" : "danger"} tabIndex={0}>
        {status === "partial" ? <AlertTriangle /> : <ShieldAlert />}
        {status === "partial" ? `${bad} number${bad === 1 ? "" : "s"} unverified` : "Couldn't verify numbers"}
      </Badge>
    </Tooltip>
  );
}
