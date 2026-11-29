import { useEffect, useState } from "react";
import { useAsk } from "@/lib/ask";
import { Button } from "./ui/button";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "./ui/dialog";
import { Input, Label } from "./ui/fields";

/** The one place the app asks a short question: a line of text, or a yes before something is removed. */
export function AskHost() {
  const req = useAsk((s) => s.req);
  const settle = useAsk((s) => s.settle);
  const [val, setVal] = useState("");
  useEffect(() => { setVal(req?.initial || ""); }, [req?.id]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (!req) return null;
  const text = req.kind === "text";
  const ok = !text || req.optional || val.trim() !== "";
  const submit = () => { if (ok) settle(req.id, text ? val.trim() : true); };
  return (
    <Dialog open onOpenChange={(o) => { if (!o) settle(req.id, text ? null : false); }}>
      <DialogContent className="top-[22vh] max-w-md" data-ask={req.kind}>
        <DialogHeader title={req.title} description={req.body} />
        <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
          {text ? (
            <DialogBody>
              {req.label ? <Label>{req.label}</Label> : null}
              <Input value={val} onChange={(e) => setVal(e.target.value)} placeholder={req.placeholder} autoFocus onFocus={(e) => e.target.select()} data-ask-input />
            </DialogBody>
          ) : null}
          <DialogFooter>
            <Button variant="ghost" onClick={() => settle(req.id, text ? null : false)} data-ask-cancel>Cancel</Button>
            <Button type="submit" variant={req.danger ? "destructive-fill" : "primary"} disabled={!ok} autoFocus={!text} data-ask-ok>{req.action || (text ? "Save" : "OK")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
