export function normalizeQuestionToken(value: any): string {
  return String(value ?? "").trim().toUpperCase().replace(/\s+/g, "");
}

function cleanSubquestionPartCasePreserving(base: any, sub: any): string {
  const baseToken = normalizeQuestionToken(base);
  let raw = String(sub ?? "").trim();
  if (!raw) return "";
  if (!baseToken) return raw;
  const upper = raw.toUpperCase();
  if (upper === baseToken) return "";
  if (upper.startsWith(`${baseToken}(`)) {
    raw = raw.slice(baseToken.length).trim();
  } else if (
    upper.startsWith(`${baseToken}.`) ||
    upper.startsWith(`${baseToken}-`) ||
    upper.startsWith(`${baseToken}_`) ||
    upper.startsWith(`${baseToken} `)
  ) {
    raw = raw.slice(baseToken.length).replace(/^[\s.\-_/]+/, "").trim();
  } else if (upper.startsWith(baseToken)) {
    const rest = raw.slice(baseToken.length);
    if (rest && !/^\d/.test(rest)) {
      raw = rest.trim();
    }
  }
  if (raw.startsWith("(") && raw.endsWith(")")) {
    raw = raw.slice(1, -1).trim();
  }
  return raw;
}

export function cleanSubquestionPart(base: any, sub: any): string {
  return normalizeQuestionToken(cleanSubquestionPartCasePreserving(base, sub));
}

export function canonicalQuestionKey(value: any): string {
  const raw = String(value ?? "").trim();
  if (!raw) return "";
  const openIdx = raw.indexOf("(");
  const closeIdx = raw.lastIndexOf(")");
  if (openIdx > 0 && closeIdx > openIdx) {
    const base = raw.slice(0, openIdx).trim();
    const inner = cleanSubquestionPart(base, raw.slice(openIdx + 1, closeIdx));
    const suffix = normalizeQuestionToken(raw.slice(closeIdx + 1));
    const key = normalizeQuestionToken(base);
    return inner ? `${key}(${inner})${suffix}` : `${key}${suffix}`;
  }
  return normalizeQuestionToken(raw);
}

interface ParsedToken {
  base: string;
  sub: string;
  suffix: string;
  path: string;
}

function parseToken(value: any): ParsedToken {
  const key = canonicalQuestionKey(value);
  const openIdx = key.indexOf("(");
  const closeIdx = key.indexOf(")", openIdx + 1);
  if (openIdx >= 0 && closeIdx > openIdx) {
    const base = key.slice(0, openIdx);
    const sub = key.slice(openIdx + 1, closeIdx);
    const suffix = key.slice(closeIdx + 1);
    return { base, sub, suffix, path: sub ? `${base}.${sub}` : base };
  }
  return { base: key, sub: "", suffix: "", path: key };
}

export function tokensOverlap(left: any, right: any): boolean {
  const a = parseToken(left);
  const b = parseToken(right);
  if (!a.base || !b.base) return false;
  if (a.suffix && b.suffix && a.suffix !== b.suffix) return false;
  return (
    a.path === b.path ||
    a.path.startsWith(`${b.path}.`) ||
    b.path.startsWith(`${a.path}.`)
  );
}

function answerIdentityTokens(questionId: any, subquestionId?: any): string[] {
  const rawQid = String(questionId ?? "").trim();
  if (!rawQid) return [];
  const candidates = [rawQid];
  const rawSub = String(subquestionId ?? "").trim();
  if (rawSub) {
    const cleaned = cleanSubquestionPartCasePreserving(rawQid, rawSub);
    if (cleaned) {
      const candidate = `${rawQid} (${cleaned})`;
      if (canonicalQuestionKey(candidate) !== canonicalQuestionKey(rawQid)) {
        candidates.push(candidate);
      }
    }
  }
  return candidates;
}

export function tokenMatchesAnswer(
  token: any,
  questionId: any,
  subquestionId?: any
): boolean {
  const request = parseToken(token);
  if (!request.base) return false;
  for (const candidateToken of answerIdentityTokens(questionId, subquestionId)) {
    const candidate = parseToken(candidateToken);
    if (!candidate.base) continue;
    if (
      request.suffix &&
      candidate.suffix &&
      request.suffix !== candidate.suffix
    ) {
      continue;
    }
    if (
      candidate.path === request.path ||
      candidate.path.startsWith(`${request.path}.`)
    ) {
      return true;
    }
  }
  return false;
}

export function tokenForAnswer(
  tokens: string[],
  questionId?: string | null,
  subquestionId?: string | null
): string | null {
  for (const token of tokens) {
    if (tokenMatchesAnswer(token, questionId, subquestionId)) {
      return token;
    }
  }
  return null;
}

export function parseQuestionIds(raw: any): string[] {
  if (!raw) return [];
  if (Array.isArray(raw)) return raw.map(String).filter(Boolean);
  try {
    const parsed = JSON.parse(String(raw));
    return Array.isArray(parsed) ? parsed.map(String).filter(Boolean) : [];
  } catch {
    return [];
  }
}

export function formatQuestionTokenForDisplay(token: any): string {
  const raw = String(token ?? "").trim();
  const match = raw.match(/^(.+?)\s*\((.+)\)(\s*#\d+)?$/);
  if (!match) return raw;
  const base = match[1].trim();
  const inner = match[2].trim();
  const suffix = match[3] || "";
  const cleanedSub = cleanSubquestionPartCasePreserving(base, inner);
  return cleanedSub ? `${base} (${cleanedSub})${suffix}` : `${base}${suffix}`;
}

export function answerDisplayLabel(answer: {
  question_id?: string | null;
  subquestion_id?: string | null;
} | null | undefined): string {
  const qid = String(answer?.question_id ?? "").trim();
  if (!qid) return "";
  if (canonicalQuestionKey(qid).includes("(")) {
    return formatQuestionTokenForDisplay(qid);
  }
  const cleanedSub = cleanSubquestionPartCasePreserving(
    qid,
    answer?.subquestion_id
  );
  return cleanedSub ? `${qid} (${cleanedSub})` : qid;
}

export function requestCoversAnswer(
  request: any,
  answer: { question_id?: string | null; subquestion_id?: string | null } | null | undefined
): boolean {
  if (!request || !answer) return false;
  return Boolean(
    tokenForAnswer(
      parseQuestionIds(request.question_ids_json),
      answer.question_id,
      answer.subquestion_id
    )
  );
}

export function coveringTokenForAnswer(
  request: any,
  answer: { question_id?: string | null; subquestion_id?: string | null } | null | undefined
): string | null {
  if (!request || !answer) return null;
  return tokenForAnswer(
    parseQuestionIds(request.question_ids_json),
    answer.question_id,
    answer.subquestion_id
  );
}

export function decisionForAnswer(
  request: any,
  answer: { question_id?: string | null; subquestion_id?: string | null } | null | undefined
): any | null {
  if (!request || !answer) return null;
  const token = coveringTokenForAnswer(request, answer);
  if (!token) return null;
  const decisions = Array.isArray(request.question_decisions)
    ? request.question_decisions
    : [];
  const key = canonicalQuestionKey(token);
  return (
    decisions.find(
      (decision: any) => canonicalQuestionKey(decision?.question_id) === key
    ) || null
  );
}

export function findAnswerForRequest(
  request: any,
  answers: any[] | null | undefined
): any | null {
  if (!request || !Array.isArray(answers) || answers.length === 0) return null;
  const tokens = parseQuestionIds(request.question_ids_json);
  for (const token of tokens) {
    const match = answers.find((answer) =>
      tokenMatchesAnswer(token, answer?.question_id, answer?.subquestion_id)
    );
    if (match) return match;
  }
  return null;
}

export function isPendingRevaluation(request: any): boolean {
  return (
    request?.status === "SUBMITTED" || request?.status === "UNDER_REVIEW"
  );
}

export function isResolvedRevaluation(request: any): boolean {
  return request?.status === "RESOLVED";
}

export function pendingQuestionTokens(
  requests: any[] | null | undefined
): string[] {
  const seen = new Set<string>();
  const tokens: string[] = [];
  const add = (token: any) => {
    const raw = String(token ?? "").trim();
    const key = canonicalQuestionKey(raw);
    if (!raw || !key || seen.has(key)) return;
    seen.add(key);
    tokens.push(raw);
  };
  for (const request of Array.isArray(requests) ? requests : []) {
    if (!isPendingRevaluation(request)) continue;
    for (const token of parseQuestionIds(request?.question_ids_json)) add(token);
  }
  return tokens;
}

export function resolvedQuestionTokens(
  requests: any[] | null | undefined
): string[] {
  const seen = new Set<string>();
  const tokens: string[] = [];
  const add = (token: any) => {
    const raw = String(token ?? "").trim();
    const key = canonicalQuestionKey(raw);
    if (!raw || !key || seen.has(key)) return;
    seen.add(key);
    tokens.push(raw);
  };
  for (const request of Array.isArray(requests) ? requests : []) {
    const decisions = Array.isArray(request?.question_decisions)
      ? request.question_decisions
      : [];
    for (const decision of decisions) {
      add(decision?.question_id);
    }
    // Legacy RESOLVED requests predate per-question decision rows; their
    // requested tokens still count as finalized and locked.
    if (isResolvedRevaluation(request)) {
      for (const token of parseQuestionIds(request?.question_ids_json)) {
        add(token);
      }
    }
  }
  return tokens;
}

export function tokenConflictsWithAny(
  token: any,
  existingTokens: string[]
): boolean {
  return existingTokens.some((existing) => tokensOverlap(token, existing));
}

export function answerQuestionToken(answer: {
  question_id?: string | null;
  subquestion_id?: string | null;
} | null | undefined): string {
  const qid = String(answer?.question_id ?? "").trim();
  if (!qid) return "";
  if (canonicalQuestionKey(qid).includes("(")) return qid;
  const cleanedSub = cleanSubquestionPartCasePreserving(
    qid,
    answer?.subquestion_id
  );
  return cleanedSub ? `${qid} (${cleanedSub})` : qid;
}
