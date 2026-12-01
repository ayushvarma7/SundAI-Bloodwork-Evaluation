import clsx from "clsx";
import { toggleBookmark, useBookmarks } from "../lib/bookmarks";

export function BookmarkStar({ id, size = "lg" }: { id: string; size?: "lg" | "sm" }) {
  const on = useBookmarks().includes(id);
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        toggleBookmark(id);
      }}
      aria-pressed={on}
      aria-label={on ? "Remove bookmark" : "Bookmark this run"}
      title={on ? "Bookmarked: click to remove" : "Bookmark this run"}
      className={clsx(
        "inline-flex shrink-0 items-center justify-center rounded-full transition-all hover:scale-110 active:scale-95",
        size === "lg" ? "h-10 w-10 text-2xl" : "h-7 w-7 text-base",
        on ? "bg-amber-50 text-amber-500 ring-1 ring-amber-200" : "text-slate-300 hover:bg-slate-100 hover:text-amber-400",
      )}
    >
      {on ? "★" : "☆"}
    </button>
  );
}
