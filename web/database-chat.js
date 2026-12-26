"use strict";

function databaseChat(data) {
  const available = sources.filter(s => s.rights.includes("query-data") && s.seen && !s.agent &&
    ["PostgreSQL","MySQL"].includes(s.kind) && data.builds.some(b => b.ref === s.ref && b.status === "published"));
  if (!available.length) return;
  function add(parent, tag, text="", cls="") {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = cls;
    parent.append(node);
    return node;
  }
  const panel = add(content,"section","","databaseChat");
  const title = add(panel,"div","","chatHead");
  add(title,"h2","Database chat");
  add(title,"span","Live · Read only","tag");
  const toolbar = add(panel,"div","","chatHead");
  const source = choices(toolbar,"Source",available.map(s => [s.ref,s.ref]));
  const model = choices(toolbar,"Planner",[["","Local"]]);
  let context = "", serial = 0;
  const log = add(panel,"div","","chatLog");
  log.setAttribute("aria-live","polite");
  const prompts = add(panel,"div","","chatHead");
  const composer = add(panel,"div","","chatHead");
  const input = add(composer,"input");
  input.maxLength = 400;
  input.placeholder = "Ask a question about the live database…";
  input.setAttribute("aria-label","Database question");
  function resetChat() {
    serial++;
    context = "";
    log.replaceChildren();
    input.value = "";
    model.length = 1;
    const selected = available.find(s => s.ref === source.value);
    if (selected.rights.includes("export-metadata")) {
      for (const s of sources.filter(s => s.kind==="AI" && s.rights.includes("inference") && data.profiles[s.ref]))
        model.add(new Option(s.ref+" · Preview before sending",s.ref));
    }
    prompts.replaceChildren();
    const first = entries(selected).map(([,f]) => f).find(f => ["Public","Internal"].includes(f.label));
    for (const q of ["List tables","Show foreign keys",first && "How many rows in " + first.group + "?"].filter(Boolean))
      button(prompts,q,() => { input.value = q; input.focus(); },"secondary");
  }
  source.onchange = resetChat;
  button(toolbar,"New chat",resetChat,"secondary");
  resetChat();

  function display(turn, result) {
    add(turn,"p",result.answer,"chatReply");
    const details = add(turn,"details");
    add(details,"summary",result.source + " · Schema " + result.revision + " · " +
      (result.sql ? "Query and evidence" : "Verified metadata"));
    add(details,"small","Publication " + result.publication.slice(0,8));
    if (result.sql) {
      add(details,"pre",result.sql);
      if (result.plan) add(details,"pre",JSON.stringify(result.plan,null,2));
    }
    if (result.chart) {
      const chart = add(turn,"div","","chatChart");
      const max = Math.max(...result.rows.map(r => Math.abs(Number(r.at(-1)))),0);
      for (const r of result.rows.slice(0,12)) {
        const line = add(chart,"div");
        const caption = r.slice(0,-1).map(x => x ?? "Unassigned").join(" · ");
        add(line,"span",caption).title = caption;
        const track = add(line,"div");
        const value = Number(r.at(-1));
        const bar = add(track,"i");
        bar.style.width = (max ? Math.abs(value)/max*100 : 0) + "%";
        if (value<0) bar.style.background = "#bc513f";
        add(line,"b",r.at(-1) ?? "—");
      }
      if (result.rows.length>12) add(chart,"small","First 12 groups shown. See the table for all groups.");
    }
    if (result.rows.length && (result.columns.length>1 || !result.sql)) {
      const wrap = add(turn,"div","","chatTable");
      const table = add(wrap,"table");
      const head = add(table,"tr");
      result.columns.forEach(c => add(head,"th",c));
      for (const row of result.rows) {
        const tr = add(table,"tr");
        row.forEach(cell => add(tr,"td",cell ?? "—"));
      }
    }
  }

  const submit = button(composer,"Ask",async () => {
    const question = input.value.trim();
    if (!question) return;
    const turn = add(log,"article");
    const token = ++serial;
    add(turn,"b",question);
    const status = add(turn,"p","Checking access and live schema…");
    const payload = {ref:source.value,question,context,provider:model.value};
    input.value = "";
    const current = () => panel.isConnected && token===serial;
    async function send() {
      try {
        const response = await request("intelligence/ask",payload);
        if (!current()) return;
        if (response.preview) {
          status.textContent = "Waiting for approval. No external request sent.";
          modal("Review external planning","<p>One provider call may incur charges. Review the question and metadata before sending. Results stay local.</p>");
          add(body,"b",response.preview.destination);
          add(body,"pre",JSON.stringify(response.preview.payload,null,2));
          button(body,"Authorize one planner call",async () => {
            if (!current()) return;
            payload.approval = response.approval;
            dialog.close();
            submit.disabled = true;
            status.textContent = "Planning and verifying the query…";
            try { await send(); } finally { submit.disabled = false; }
          });
          return;
        }
        context = response.context;
        status.remove();
        display(turn,response);
      } catch (error) {
        if (current()) status.textContent = error.message;
      }
      log.scrollTop = log.scrollHeight;
    }
    await send();
  });
  input.onkeydown = e => { if (e.key==="Enter") submit.click(); };
  add(panel,"small","Follow up on the last query for 20 minutes. New chat clears the conversation here. Query results stay local.");
}
