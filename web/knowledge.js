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

async function knowledgePage(view) {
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
  row("Build knowledge","Select catalog fields, preview the plan and review each draft before publication.");
  for (const s of sources.filter(s => s.kind !== "AI" && s.seen)) {
    const el = row(s.ref,entries(s).length + " fields · Revision " + s.revision);
    if (s.rights.includes("authorize-export"))
      button(el,"AI allowlist",() => selectFields(s,true),"secondary");
    if (s.rights.includes("curate"))
      button(el,"Build draft",() => selectFields(s,false));
    else if (!s.rights.includes("publish-knowledge"))
      el.querySelector("div").append("Request draft access from your administrator.");
  }
  if (!data.builds.length) row("No current drafts or published entities","Start with a discovered source in Data.");
  for (const item of data.builds.sort((a,b) => b.at-a.at)) {
    const el = row(item.ref + " · " + item.result.entities.length + " entities",item.model + " · " + when(item.at),item.status);
    button(el,"Inspect",() => entityMap(item,sources.find(s => s.ref === item.ref)),"secondary");
  }

  function selectFields(s,editing) {
    modal(editing ? "AI field allowlist" : "Select fields","<b>" + escapeText(s.ref) + "</b>");
    const permitted = data.exports[s.ref] || [];
    const options = [["","Local · group by source table"]];
    if (s.rights.includes("export-metadata")) for (const ai of providers)
      if (ai.rights.includes("inference") && activeInventoryModel(ai) && ai.protection !== "Disabled" && data.profiles[ai.ref])
        options.push([ai.ref,ai.ref + " · " + data.profiles[ai.ref].model]);
    const provider = !editing && choices(body,"Method",options);
    body.append(editing ? "Only reviewed Public and Internal fields are eligible. Saving replaces the full list." :
      "Select any discovered fields locally. External AI is limited to 100 approved fields.");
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
    function count() {
      total.textContent = fields.filter(([,box]) => box.checked).length + " selected · " +
        fields.filter(([,box]) => !box.parentNode.hidden && !box.disabled).length + " available in this search";
    }
    list.onchange = count;
    for (const [label,value] of [["Select visible",true],["Clear visible",false]]) button(tools,label,() => {
      for (const [,box] of fields) if (!box.parentNode.hidden && !box.disabled) box.checked = value;
      count();
    },"secondary");
    function filter() {
      for (const [id,box] of fields) {
        box.disabled = !!provider?.value && !permitted.includes(id);
        if (box.disabled) box.checked = false;
        box.parentNode.hidden = !box.parentNode.textContent.toLowerCase().includes(search.value.toLowerCase());
      }
      count();
    }
    filter();
    search.oninput = filter;
    if (provider) provider.onchange = filter;
    if (!fields.length) list.textContent = "No eligible fields. Review classifications in Data.";
    button(body,editing ? "Save allowlist" : "Preview plan",async () => {
      const input = {ref:s.ref,selected:fields.filter(([,box]) => box.checked).map(([id]) => id),provider:provider?.value || ""};
      if (editing) {
        await request("knowledge/exports",input);
        dialog.close();
        return knowledgePage("Knowledge");
      }
      const plan = await request("knowledge/preview",input);
      modal("Review plan","<b>" + escapeText(plan.destination) + "</b><p>" +
        (input.provider ? "One external provider request. Charges may apply. The output limit does not cap input cost." :
        "Local processing only. No provider request.") + "</p><pre>" + escapeText(JSON.stringify(plan.preview,null,2)) + "</pre>");
      button(body,input.provider ? "Authorize one AI call" : "Build local draft",async () => {
        await request("knowledge/build",{...input,approval:plan.approval});
        dialog.close();
        await knowledgePage("Knowledge");
      });
    });
  }
}
