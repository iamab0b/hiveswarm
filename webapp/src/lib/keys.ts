/**
 * The app's own key combinations. All of them are Ctrl+Shift+something, so nothing an agent's terminal needs is
 * taken away: a terminal lets these through to the app and keeps every other key.
 *
 *   Ctrl+Shift+H        the Home chat
 *   Ctrl+Shift+1 … 9    a project's workspace, in the order of the Control tab's list
 *   Ctrl+Shift+arrows   move focus between tiles
 *   Ctrl+Shift+Z        zoom the focused tile to the whole workspace, and back
 *   Ctrl+Shift+D        details of the focused tile
 *   Ctrl+Shift+U        the newest tile that needs you, wherever it is
 *   Ctrl+Shift+F        find in the focused terminal
 *   Ctrl+Shift+S        a plain shell as a new tile
 *   Ctrl+Shift+B        the sidebar
 *   Ctrl+Shift+K        the command menu
 *   Ctrl+Shift+O        the Work tab, and back to the terminals
 *   Ctrl+Shift+P        the Control tab, and back to the terminals
 */
export type AppKey =
  | { kind: "home" }
  | { kind: "project"; index: number }
  | { kind: "focus"; dir: "left" | "right" | "up" | "down" }
  | { kind: "zoom" }
  | { kind: "detail" }
  | { kind: "unread" }
  | { kind: "find" }
  | { kind: "shell" }
  | { kind: "sidebar" }
  | { kind: "menu" }
  | { kind: "work" }
  | { kind: "control" };

interface KeyLike { ctrlKey: boolean; shiftKey: boolean; altKey: boolean; metaKey: boolean; code: string }

const LETTERS: Record<string, AppKey> = {
  KeyH: { kind: "home" }, KeyZ: { kind: "zoom" }, KeyD: { kind: "detail" }, KeyP: { kind: "control" }, KeyU: { kind: "unread" },
  KeyF: { kind: "find" }, KeyS: { kind: "shell" }, KeyB: { kind: "sidebar" }, KeyK: { kind: "menu" }, KeyO: { kind: "work" },
};

export function appKey(ev: KeyLike): AppKey | null {
  if (!ev.ctrlKey || !ev.shiftKey || ev.altKey || ev.metaKey) return null;
  const c = ev.code;
  if (LETTERS[c]) return LETTERS[c];
  if (/^Digit[1-9]$/.test(c)) return { kind: "project", index: Number(c.slice(5)) - 1 };
  if (c === "ArrowLeft") return { kind: "focus", dir: "left" };
  if (c === "ArrowRight") return { kind: "focus", dir: "right" };
  if (c === "ArrowUp") return { kind: "focus", dir: "up" };
  if (c === "ArrowDown") return { kind: "focus", dir: "down" };
  return null;
}

export function isAppCombo(ev: KeyLike): boolean {
  return appKey(ev) !== null;
}

export const KEY_HELP: [string, string][] = [
  ["Ctrl+Shift+H", "the Home chat: a chat agent that belongs to no project"],
  ["Ctrl+Shift+1 … 9", "a project's workspace, numbered as on the Control tab"],
  ["Ctrl+Shift+← → ↑ ↓", "move focus to the tile on that side"],
  ["Ctrl+Shift+Z", "zoom the focused tile to the whole workspace, and back"],
  ["Ctrl+Shift+D", "details of the focused tile: events, diff, standing orders, actions"],
  ["Ctrl+Shift+U", "jump to the newest tile that needs you, in whichever workspace it is"],
  ["Ctrl+Shift+F", "find in the focused terminal: what is on screen and its history"],
  ["Ctrl+Shift+S", "open a plain shell as a tile in this workspace"],
  ["Ctrl+Shift+B", "show or hide the sidebar"],
  ["Ctrl+Shift+K", "the command menu: go anywhere, open an issue, create one"],
  ["Ctrl+Shift+O", "the Work tab, and back to the terminals"],
  ["Ctrl+Shift+P", "the Control tab, and back to the terminals"],
  ["Shift+Esc", "leave a terminal without sending it a key"],
  ["Ctrl+Shift+C / right-click", "copy the selection / paste"],
];

/** Keys of the Work tab. They are plain letters, so they only act while you are not typing into a field. */
export const WORK_KEYS: [string, string][] = [
  ["C", "create an issue"],
  ["Ctrl+K  or  /", "the command menu  /  filter the list"],
  ["J K  or  ↓ ↑", "move down and up a list"],
  ["Enter", "open the selected issue"],
  ["Space", "peek at the selected issue without leaving the list"],
  ["Esc", "close the peek, or go back"],
  ["S  P  A", "status, priority, delegate of the selected issue"],
  ["G then I  M  R  A", "go to Inbox, My issues, Reviews, All issues"],
  ["G then T  B  G  W  D", "go to Triage, Issues, Goals, Waves, Pages of the current project"],
  ["1  2  3  H", "in Triage: accept, decline, mark duplicate, snooze"],
  ["Y", "in Triage: do what the first pass suggested"],
  ["E  U  H", "in the Inbox: archive, mark unread, snooze"],
];
