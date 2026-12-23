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

const DUP_SUFFIX_RE = /#\s*(\d+)\s*$/;
const TEXT_SEPARATOR_RE = /[._\-\s]+/;
const DIGIT_LETTER_BOUNDARY_RE = /([0-9])([A-Z])/g;

function lexTokenParts(raw: string): Array<["text" | "group", string]> {
  const parts: Array<["text" | "group", string]> = [];
  let index = 0;
  while (index < raw.length) {
    if (raw[index] === "(") {
      const close = raw.indexOf(")", index + 1);
      if (close === -1) {
        const tail = raw.slice(index + 1);
        if (tail.trim()) parts.push(["text", tail]);
        break;
      }
      parts.push(["group", raw.slice(index + 1, close)]);
      index = close + 1;
    } else {
      const nextOpen = raw.indexOf("(", index);
      const end = nextOpen === -1 ? raw.length : nextOpen;
      const text = raw.slice(index, end);
      index = end;
      if (text.trim()) parts.push(["text", text]);
    }
  }
  return parts;
}

function textTokenSegments(text: string): string[] {
  const segments: string[] = [];
  for (const chunk of text.trim().split(TEXT_SEPARATOR_RE)) {
    if (!chunk) continue;
    for (const piece of chunk.replace(DIGIT_LETTER_BOUNDARY_RE, "$1 $2").split(/\s+/)) {
      if (piece) segments.push(piece);
    }
  }
  return segments;
}

function parseTokenSegments(
  value: any,
  collectSuffix: boolean = true
): { segments: string[]; suffix: string } {
  let raw = String(value ?? "").trim().toUpperCase();
  let suffix = "";
  if (collectSuffix) {
    const match = raw.match(DUP_SUFFIX_RE);
    if (match) {
      suffix = `#${Number(match[1])}`;
      raw = raw.slice(0, match.index).trim();
    }
  }
  if (!raw) return { segments: [], suffix };

  const segments: string[] = [];
  for (const [kind, content] of lexTokenParts(raw)) {
    if (kind === "text") {
      segments.push(...textTokenSegments(content));
      continue;
    }
    let groupSegments = parseTokenSegments(content, false).segments;
    if (groupSegments.length === 0) continue;

    if (segments.length > 0) {
      if (
        groupSegments.length === segments.length &&
        groupSegments.every((seg, i) => seg === segments[i])
      ) {
        continue;
      }
      if (
        groupSegments.length > segments.length &&
        segments.every((seg, i) => groupSegments[i] === seg)
      ) {
        groupSegments = groupSegments.slice(segments.length);
      }
      if (groupSegments.length === 0) continue;
    }

    const groupLen = groupSegments.length;
    if (
      segments.length >= groupLen &&
      groupSegments.every(
        (seg, i) => seg === segments[segments.length - groupLen + i]
      )
    ) {
      continue;
    }
    segments.push(...groupSegments);
  }
  return { segments, suffix };
}

export function canonicalQuestionKey(value: any): string {
  const { segments, suffix } = parseTokenSegments(value);
  return segments.length > 0 ? `${segments.join(".")}${suffix}` : "";
}

interface ParsedToken {
  segments: string[];
  suffix: string;
  path: string;
}

function parseToken(value: any): ParsedToken {
  const { segments, suffix } = parseTokenSegments(value);
  return { segments, suffix, path: segments.join(".") };
}

export function tokensOverlap(left: any, right: any): boolean {
  const a = parseToken(left);
  const b = parseToken(right);
  if (a.segments.length === 0 || b.segments.length === 0) return false;
  if (a.suffix && b.suffix && a.suffix !== b.suffix) return false;
  const shorter = Math.min(a.segments.length, b.segments.length);
  for (let i = 0; i < shorter; i += 1) {
    if (a.segments[i] !== b.segments[i]) return false;
  }
  return true;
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
  if (request.segments.length === 0) return false;
  for (const candidateToken of answerIdentityTokens(questionId, subquestionId)) {
    const candidate = parseToken(candidateToken);
    if (candidate.segments.length < request.segments.length) continue;
    if (
      request.segments.every((seg, i) => candidate.segments[i] === seg)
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
  if (!raw) return "";
  const { segments, suffix } = parseTokenSegments(raw);
  if (segments.length <= 1) return `${raw}${suffix && !raw.includes("#") ? suffix : ""}`;
  return `${segments[0]} (${segments.slice(1).join(".")})${suffix}`;
}

export function answerQuestionToken(answer: {
  question_id?: string | null;
  subquestion_id?: string | null;
} | null | undefined): string {
  const qid = String(answer?.question_id ?? "").trim();
  if (!qid) return "";
  if (qid.includes("(")) return qid;
  const cleanedSub = cleanSubquestionPartCasePreserving(
    qid,
    answer?.subquestion_id
  );
  const candidate = cleanedSub ? `${qid} (${cleanedSub})` : qid;
  if (canonicalQuestionKey(candidate) === canonicalQuestionKey(qid)) {
    return qid;
  }
  return candidate;
}

export function answerDisplayLabel(answer: {
  question_id?: string | null;
  subquestion_id?: string | null;
} | null | undefined): string {
  const token = answerQuestionToken(answer);
  return token ? formatQuestionTokenForDisplay(token) : "";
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
