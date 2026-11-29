import { create } from "zustand";

/** Questions the app asks in a small dialog of its own. The browser's `prompt()` does not exist in the desktop
 *  app, and a native box would take the keyboard away from the page, so nothing here uses either. */
export interface AskRequest {
  id: number;
  kind: "text" | "confirm";
  title: string;
  body?: string;
  label?: string;
  initial?: string;
  placeholder?: string;
  action?: string;
  danger?: boolean;
  /** an empty answer is an answer (clearing a field, an optional reason) */
  optional?: boolean;
  resolve: (v: string | boolean | null) => void;
}

interface AskState {
  req: AskRequest | null;
  open: (r: Omit<AskRequest, "id">) => void;
  settle: (id: number, v: string | boolean | null) => void;
}

let seq = 0;

export const useAsk = create<AskState>((set, get) => ({
  req: null,
  open: (r) => {
    const cur = get().req;
    if (cur) cur.resolve(cur.kind === "confirm" ? false : null);
    set({ req: { ...r, id: ++seq } });
  },
  settle: (id, v) => {
    const cur = get().req;
    if (!cur || cur.id !== id) return;
    set({ req: null });
    cur.resolve(v);
  },
}));

type TextOptions = Pick<AskRequest, "title" | "body" | "label" | "initial" | "placeholder" | "action" | "optional">;
type ConfirmOptions = Pick<AskRequest, "title" | "body" | "action" | "danger">;

/** Ask for one line of text. Resolves to what was typed (trimmed), or null when the dialog was dismissed. Without
 *  `optional`, an empty answer cannot be submitted. */
export function askText(o: TextOptions): Promise<string | null> {
  return new Promise((resolve) => useAsk.getState().open({ ...o, kind: "text", resolve: (v) => resolve(typeof v === "string" ? v : null) }));
}

/** Ask a yes or no question. Resolves to true only when the action button was pressed. */
export function askConfirm(o: ConfirmOptions): Promise<boolean> {
  return new Promise((resolve) => useAsk.getState().open({ ...o, kind: "confirm", resolve: (v) => resolve(v === true) }));
}
