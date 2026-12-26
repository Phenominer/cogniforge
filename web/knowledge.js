"use strict";
let knowledgeTicket = 0;
function choices(parent, label, items) {
  const wrap = document.createElement("label");
  wrap.append(label);
  const select = document.createElement("select");
  for (const [value,text] of items) select.add(new Option(text,value));
  wrap.append(select);
  parent.append(wrap);
  return select;
}

async function knowledgePage(view, openId) {
  const ticket = ++knowledgeTicket;
  $("#connect").hidden = true;
  $("nav").replaceChildren();
  content.replaceChildren();
  $("#context").textContent = organization ? organization + " · " + account.label : "Sign in to access your workspace.";
  button($("nav"),"Entity drafts",() => knowledgePage("Knowledge")).setAttribute("aria-current","true");
  button($("nav"),"Models",() => openModels());
  if (!organization) {
    button(row("Sign in to continue","Your role determines access."),"Sign in",() => signIn());
    return;
  }
  const data = await request("knowledge");
  if (ticket !== knowledgeTicket || location.pathname !== "/knowledge" || !organization) return;
  const providers = sources.filter(s => s.kind === "AI");
  databaseChat(data);
  for (const source of sources.filter(s => ["PostgreSQL","MySQL"].includes(s.kind) && s.seen))
    await graphSearchPanel(source,data,ticket);
  if (ticket !== knowledgeTicket || location.pathname !== "/knowledge" || !organization) return;
  row("Knowledge graphs","Choose fields, connect entities and review your graph before publishing. AI is optional.");
  for (const s of sources.filter(s => s.kind !== "AI" && s.seen)) {
    const el = row(s.ref,entries(s).length + " fields · Revision " + s.revision);
    if (s.rights.includes("authorize-export"))
      button(el,"AI allowlist",() => selectFields(s,true),"secondary");
    if (s.rights.includes("curate"))
      button(el,"Create graph",() => selectFields(s,false));
    else if (!s.rights.includes("publish-knowledge"))
      el.querySelector("div").append("Request draft access from your administrator.");
  }
  if (!data.builds.length) row("No current drafts or published entities","Start with a discovered source in Data.");
  for (const item of data.builds.sort((a,b) => b.at-a.at)) {
    const el = row(item.ref + " · " + item.result.entities.length + " entities",item.model + " · " + when(item.at),item.status);
    const source = sources.find(s => s.ref === item.ref);
    const open = () => entityMap(item,source);
    button(el,item.status === "draft" && source.rights.includes("curate") ? "Edit graph" : "View graph",open,"secondary");
    if (item.id === openId) open();
  }

  function selectFields(s,editing,resume="") {
    modal(editing ? "AI field allowlist" : "Select fields","<b>" + escapeText(s.ref) + "</b>");
    const permitted = data.exports[s.ref] || [];
    const options = [["","Local · infer relationships from field names"]];
    if (s.rights.includes("export-metadata")) for (const ai of providers)
      if (ai.rights.includes("inference") && activeInventoryModel(ai) && ai.protection !== "Disabled" && data.profiles[ai.ref])
        options.push([ai.ref,ai.ref + " · " + data.profiles[ai.ref].model]);
    const provider = !editing && choices(body,"Method",options);
    if (provider && resume) provider.value = resume;
    body.append(editing ? "For external AI only. Local search uses your published graph and needs no allowlist. Saving replaces the full list." :
      "Select any discovered fields locally. External AI is limited to 100 approved fields.");
    const guidance = document.createElement("div");
    guidance.className = "aiGuide";
    body.append(guidance);
    const search = document.createElement("input");
    search.type = "search";
    search.placeholder = "Find a table or column";
    const list = document.createElement("div");
    list.className = "fieldList";
    const tools = document.createElement("div");
    tools.className = "switches";
    const total = document.createElement("small");
    body.append(search,tools,total,list);
    const fields = [];
    for (const [id,f] of entries(s)) {
      if (editing && !["Public","Internal"].includes(f.label)) continue;
      const box = checkOption(list,f.group + "." + f.name,editing && permitted.includes(id));
      fields.push([id,box]);
    }
    let submit;
    function count() {
      const n = fields.filter(([,box]) => box.checked).length;
      const limited = editing || provider.value;
      total.textContent = n + (limited ? " of 100" : "") + " selected · " +
        fields.filter(([,box]) => !box.parentNode.hidden && !box.disabled).length + " available in this search";
      if (limited && n > 100) total.append(" · Narrow your selection to 100 fields.");
      if (submit) submit.disabled = (!editing && !n) || (limited && n > 100);
    }
    list.onchange = count;
    for (const [label,value] of [["Select visible",true],["Clear visible",false]]) button(tools,label,() => {
      if (value && editing && fields.filter(([,box]) => box.checked || !box.parentNode.hidden).length > 100)
        throw Error("More than 100 fields. Search for a table or column before selecting all matches.");
      $("#error").textContent = "";
      for (const [,box] of fields) if (!box.parentNode.hidden && !box.disabled) box.checked = value;
      count();
    },"secondary");
    function filter() {
      const external = provider?.value;
      guidance.replaceChildren();
      if (external || editing) {
        const eligible = entries(s).filter(([,f]) => ["Public","Internal"].includes(f.label)).length;
        guidance.append(permitted.length + " fields approved for AI · " + eligible + " eligible after classification. ");
        if (!eligible) guidance.append("Review fields in Data first. Only Public or Internal fields can be shared. ");
        if (eligible && !editing) {
          if (s.rights.includes("authorize-export"))
            button(guidance,"Manage AI allowlist",() => selectFields(s,true,external),"secondary");
          else guidance.append("Ask a member with export approval rights to allow fields.");
        }
        if (pending(s) && s.rights.includes("review"))
          button(guidance,"Bulk review",() => bulkReview(s),"secondary");
        else if (pending(s)) guidance.append("Ask a reviewer to classify pending fields.");
      }
      for (const [id,box] of fields) {
        box.disabled = !!external && !permitted.includes(id);
        const f = s.fields[id];
        box.parentNode.lastChild.textContent = f.group+"."+f.name + (external || editing ?
          " · " + (f.label || "Needs review") + (box.disabled && ["Public","Internal"].includes(f.label) ? " · Needs AI approval" : "") : "");
        if (box.disabled) box.checked = false;
        box.parentNode.hidden = !box.parentNode.textContent.toLowerCase().includes(search.value.toLowerCase());
      }
      count();
    }
    filter();
    search.oninput = filter;
    if (provider) provider.onchange = filter;
    if (!fields.length) list.textContent = "No eligible fields. Review classifications in Data.";
    submit = button(body,editing ? "Save allowlist" : "Preview plan",async () => {
      const input = {ref:s.ref,selected:fields.filter(([,box]) => box.checked).map(([id]) => id),provider:provider?.value || ""};
      if (editing) {
        await request("knowledge/exports",input);
        if (resume) {
          data.exports[s.ref] = input.selected;
          return selectFields(s,false,resume);
        }
        dialog.close();
        return knowledgePage("Knowledge");
      }
      const plan = await request("knowledge/preview",input);
      if (input.provider) {
        modal("Review plan","<b>" + escapeText(plan.destination) + "</b><p>One external provider request. Charges may apply. The output limit does not cap input cost.</p><pre>" + escapeText(JSON.stringify(plan.preview,null,2)) + "</pre>");
      } else {
        modal("Preview graph","<p>We’ll look for matching names such as orders.customer_id and customers.id. Include both fields to see suggested links. No data goes to AI.</p><div class='fieldList'></div>");
        const groups = new Map();
        for (const id of input.selected) {
          const {group,name} = s.fields[id];
          if (!groups.has(group)) groups.set(group,[]);
          groups.get(group).push(name);
        }
        for (const [name,columns] of groups) {
          const detail = document.createElement("details");
          detail.innerHTML = "<summary>" + escapeText(name) + " · " + columns.length + " fields</summary>";
          detail.append(columns.join(", "));
          $(".fieldList").append(detail);
        }
      }
      button(body,input.provider ? "Authorize one AI call" : "Create draft and open graph",async () => {
        const result = await request("knowledge/build",{...input,approval:plan.approval});
        modal("Draft created","Opening your graph…");
        await knowledgePage("Knowledge",result.id);
        if (dialog.open && !$("#mapInfo")) dialog.close();
      });
    });
    count();
  }
}
