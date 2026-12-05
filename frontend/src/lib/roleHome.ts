/** Keep public-page workspace links aligned with the destinations used after sign-in. */
export function getRoleHomePath(role?: string | null): string {
  if (role === "STUDENT") return "/student/portal";
  if (role === "PARENT") return "/parent/portal";
  if (role === "BRANCH_MANAGER" || role === "INSTITUTE_DIRECTOR") {
    return "/branch/batches";
  }
  // ROOT_ADMIN, TEACHER, EVALUATOR, and other staff roles enter the staff desk.
  return "/overview";
}

export function getRoleHomeLabel(role?: string | null): string {
  if (role === "STUDENT") return "Student Portal";
  if (role === "PARENT") return "Parent Portal";
  if (role === "ROOT_ADMIN") return "Administrator Desk";
  if (role === "BRANCH_MANAGER" || role === "INSTITUTE_DIRECTOR") {
    return "Academic Console";
  }
  return "Faculty Workspace";
}
