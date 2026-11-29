import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { askConfirm } from "@/lib/ask";
import { useStore } from "@/lib/store";
import { agentLabel } from "@/lib/utils";
import { ago, useWork, work, since } from "@/lib/work";
import { EmptyState } from "../bits";
import { Button } from "../ui/button";
import { Card } from "../ui/card";
import { Input, Textarea } from "../ui/fields";
import { Markdown } from "../ui/markdown";

/** A project's pages: requirements, designs, decisions and notes that outlive one issue. Agents write most of them. */
export function PagesPage() {
  const { project = "" } = useParams();
  const [params] = useSearchParams();
  const nav = useNavigate();
  const { data } = useWork(() => work.pages(project), [project]);
  const [title, setTitle] = useState("");
  const add = async () => {
    if (!title.trim()) return;
    try {
      const p = await work.savePage({ project, title, body: "", goal: params.get("goal") || null });
      nav(`/work/pages/${p.id}?edit=1`);
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <div className="h-full overflow-y-auto" data-pages>
      <div className="mx-auto max-w-[980px] px-6 py-5">
        <div className="mb-4 flex items-end gap-3">
          <div className="min-w-0 flex-1"><div className="text-title">Pages <span className="num text-[13px] font-normal text-dim">{project}</span></div>
            <div className="text-[12px] text-muted">Markdown that belongs to the project: a brief, a design, a decision. Agents read and write them with hm_page and hm_page_write.</div></div>
          <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="New page" className="w-[260px]" onKeyDown={(e) => { if (e.key === "Enter") add(); }} data-page-title />
          <Button variant="primary" disabled={!title.trim()} onClick={add}>Create</Button>
        </div>
        {(data || []).length ? (
          <Card className="divide-y divide-border overflow-hidden">
            {(data || []).map((p) => (
              <Link key={p.id} to={`/work/pages/${p.id}`} className="flex h-10 items-center gap-3 px-4 hover:bg-surface-2" data-page-row={p.title}>
                <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-fg">{p.title}</span>
                <span className="text-[12px] text-muted">{p.updated_by === "you" ? "you" : agentLabel(p.updated_by)}</span>
                <span className="num w-10 text-right text-[11px] text-dim">{ago(p.updated_at)}</span>
              </Link>
            ))}
          </Card>
        ) : <Card><EmptyState className="min-h-[140px]" title="No pages yet" hint="The product-team specialists write requirements and design here; a security test leaves its summary. Or start one above." /></Card>}
      </div>
    </div>
  );
}

export function PageEditor() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const { data: page, reload, error } = useWork(() => work.page(id), [id]);
  const setWorkProject = useStore((s) => s.setWorkProject);
  useEffect(() => { if (page) setWorkProject(page.project); }, [page?.project, setWorkProject]);  // eslint-disable-line react-hooks/exhaustive-deps
  const editing = params.get("edit") === "1";
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  useEffect(() => { if (page && !editing) { setTitle(page.title); setBody(page.body); } }, [page, editing]);
  useEffect(() => { if (page && editing && !title) { setTitle(page.title); setBody(page.body); } /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [page?.id]);
  if (error) return <div className="p-6 text-[13px] text-muted">{error}</div>;
  if (!page) return <div className="p-6 text-[12px] text-dim">loading</div>;
  const save = async () => {
    try {
      await work.savePage({ id: page.id, project: page.project, title, body });
      setParams({});
      reload();
    } catch (e) {
      toast.error(String((e as Error).message));
    }
  };
  return (
    <div className="flex h-full min-h-0 flex-col" data-page={page.title}>
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-4">
        <Link to={`/work/p/${page.project}/pages`} className="text-[12px] text-muted hover:text-fg">{page.project} pages</Link><span className="text-dim">/</span>
        <span className="truncate text-[13px] font-semibold text-fg">{page.title}</span>
        <span className="text-[11.5px] text-dim">edited by {page.updated_by === "you" ? "you" : agentLabel(page.updated_by)} {since(page.updated_at)}</span>
        <span className="flex-1" />
        {editing ? <><Button size="sm" variant="ghost" onClick={() => setParams({})}>Cancel</Button><Button size="sm" variant="primary" onClick={save} data-page-save>Save</Button></>
          : <><Button size="sm" variant="ghost" className="hover:text-danger" onClick={() => askConfirm({ title: `Delete the page ${page.title}?`, action: "Delete", danger: true }).then((yes) => { if (yes) work.removePage(page.id).then(() => nav(`/work/p/${page.project}/pages`)); })}>delete</Button><Button size="sm" variant="secondary" onClick={() => setParams({ edit: "1" })} data-page-edit>Edit</Button></>}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[820px] px-6 py-6">
          {editing ? (
            <div className="grid gap-3">
              <Input value={title} onChange={(e) => setTitle(e.target.value)} className="h-10 text-[16px] font-semibold" />
              <Textarea value={body} onChange={(e) => setBody(e.target.value)} rows={26} autoFocus className="font-mono text-[12.5px]" placeholder="Markdown" data-page-body
                onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") save(); }} />
            </div>
          ) : (
            <div onDoubleClick={() => setParams({ edit: "1" })}>
              <h1 className="mb-4 text-[22px] font-semibold tracking-tight text-fg">{page.title}</h1>
              {page.body ? <Markdown text={page.body} className="text-[13.5px] leading-[22px]" /> : <div className="text-[13px] text-dim">Empty. Double-click to write.</div>}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
