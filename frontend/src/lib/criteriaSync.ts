export interface CriterionScoreLike {
  criterion_id: string;
  description: string;
  max_marks: number;
  awarded_marks: number;
  evidence?: string;
}

/**
 * Unambiguous boundary auto-sync:
 * - 0 final marks => all criteria set to 0
 * - maxMarks final marks => all criteria set to their max_marks
 * Partial totals leave criteria untouched so silent misattribution never happens.
 */
export function syncCriteriaOnTotalChange<T extends CriterionScoreLike>(
  criteria: T[],
  newTotal: number,
  maxMarks: number
): T[] {
  if (!criteria.length) return criteria;
  if (newTotal <= 0) {
    return criteria.map((c) => ({ ...c, awarded_marks: 0 }));
  }
  if (maxMarks > 0 && newTotal >= maxMarks) {
    return criteria.map((c) => ({ ...c, awarded_marks: Number(c.max_marks || 0) }));
  }
  return criteria;
}

/**
 * Explicit 1-click proportional distribution in 0.5-mark increments.
 */
export function distributeTotalAcrossCriteria<T extends CriterionScoreLike>(
  criteria: T[],
  targetTotal: number
): T[] {
  if (!criteria.length) return criteria;
  const totalMax = criteria.reduce((sum, c) => sum + Number(c.max_marks || 0), 0);
  if (totalMax <= 0) return criteria;

  const clampedTarget = Math.max(0, Math.min(targetTotal, totalMax));
  const roundHalf = (n: number) => Math.round(n * 2) / 2;

  const next = criteria.map((c) => {
    const cMax = Number(c.max_marks || 0);
    const share = roundHalf((clampedTarget * cMax) / totalMax);
    return {
      ...c,
      awarded_marks: Math.max(0, Math.min(cMax, share)),
    };
  });

  // Reconcile rounding remainder in 0.5-mark steps
  let diff = roundHalf(
    clampedTarget - next.reduce((sum, c) => sum + Number(c.awarded_marks || 0), 0)
  );
  let guard = 0;
  while (Math.abs(diff) >= 0.49 && guard < 200) {
    guard += 1;
    let progressed = false;
    for (let i = 0; i < next.length && Math.abs(diff) >= 0.49; i++) {
      const cMax = Number(next[i].max_marks || 0);
      if (diff > 0 && next[i].awarded_marks + 0.5 <= cMax) {
        next[i] = { ...next[i], awarded_marks: roundHalf(next[i].awarded_marks + 0.5) };
        diff = roundHalf(diff - 0.5);
        progressed = true;
      } else if (diff < 0 && next[i].awarded_marks - 0.5 >= 0) {
        next[i] = { ...next[i], awarded_marks: roundHalf(next[i].awarded_marks - 0.5) };
        diff = roundHalf(diff + 0.5);
        progressed = true;
      }
    }
    if (!progressed) break;
  }

  return next;
}
