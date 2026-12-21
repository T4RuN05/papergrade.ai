export const SUBMISSION_WINDOW_SECTION_ID = "live-examination-window";
export const SUBMISSION_WINDOW_FOCUS_EVENT = "papergrade:submission-window-focus";
export const SUBMISSION_WINDOW_VISIBILITY_EVENT = "papergrade:submission-window-visibility";

const PENDING_FOCUS_KEY = "pg_focus_submission_window";

/** Ask the portal to switch to the dashboard and smoothly scroll the live window into view. */
export function requestSubmissionWindowFocus() {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(PENDING_FOCUS_KEY, "1");
  } catch {
    // Storage may be unavailable in private/locked-down browsers; the event still handles same-page focus.
  }
  window.dispatchEvent(new Event(SUBMISSION_WINDOW_FOCUS_EVENT));
}

export function hasPendingSubmissionWindowFocus(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.sessionStorage.getItem(PENDING_FOCUS_KEY) === "1";
  } catch {
    return false;
  }
}

export function consumeSubmissionWindowFocus() {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(PENDING_FOCUS_KEY);
  } catch {
    // Ignore storage errors.
  }
}

/** Broadcast whether the live window section is currently intersecting the viewport. */
export function notifySubmissionWindowVisibility(visible: boolean) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<boolean>(SUBMISSION_WINDOW_VISIBILITY_EVENT, { detail: visible })
  );
}
