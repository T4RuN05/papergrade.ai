/**
 * Reference-counted page scroll lock shared across all drawers & modals.
 *
 * Prevents the classic overlapping-drawer race where Drawer B mounts while
 * Drawer A is still finishing its close animation, reads `overflow: "hidden"`
 * as its "original" value, and permanently locks vertical scrolling on close.
 */
let lockCount = 0;
let savedBodyOverflow = "";
let savedDocOverflow = "";
let savedBodyOverscroll = "";

export function lockPageScroll(): () => void {
  if (typeof document === "undefined") {
    return () => {};
  }

  if (lockCount === 0) {
    savedBodyOverflow = document.body.style.overflow;
    savedDocOverflow = document.documentElement.style.overflow;
    savedBodyOverscroll = document.body.style.overscrollBehavior;
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";
    document.body.style.overscrollBehavior = "none";
  }

  lockCount += 1;
  let released = false;

  return () => {
    if (released) return;
    released = true;
    lockCount = Math.max(0, lockCount - 1);
    if (lockCount === 0) {
      document.body.style.overflow = savedBodyOverflow;
      document.documentElement.style.overflow = savedDocOverflow;
      document.body.style.overscrollBehavior = savedBodyOverscroll;
    }
  };
}
