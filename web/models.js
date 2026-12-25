"use strict";

const activeInventoryModel = s => s.models?.find(m => m.id === s.activeModel && m.active !== false);
const providerSummary = s => [s.destination || "AI provider",s.seen ? s.models.length + " models" : "Awaiting discovery",
  s.activeModel ? (activeInventoryModel(s) ? "Selected · " : "Unavailable · ") + s.activeModel : "No model selected",
  s.seen && "Last discovery " + when(s.seen)].filter(Boolean).join(" · ");

function openModels(ref="") {
  history.pushState({}, "", "/models" + (ref ? "?provider=" + encodeURIComponent(ref) : ""));
  navigate(false,false);
}

async function renderModels() {
  const ticket = ++knowledgeTicket;
  document.title = "Models · CogniForge";
  $("h1").textContent = "Models";
  $("#context").textContent = "Manage provider inventories and verify model responses.";
  $("#connect").textContent = "Manage connections";
  $("#connect").onclick = () => navigate(true);
  $("nav").replaceChildren();
  content.replaceChildren();
  if (!organization) {
    button(row("Sign in to view providers","Access depends on your role."),"Sign in",() => signIn());
    return;
  }
  const providers = sources.filter(s => s.kind === "AI");
  if (!providers.length) {
    button(row("No AI providers assigned","Add an AI model inventory in Connections or ask for access."),
      "Open connections",() => navigate(true));
    return;
  }
  const current = new URLSearchParams(location.search).get("provider");
  const s = providers.find(p => p.ref === current) || providers[0];
  for (const p of providers) {
    const el = button($("nav"),p.ref,() => openModels(p.ref));
    el.setAttribute("aria-current",String(p === s));
  }
  const data = await request("knowledge");
  if (ticket !== knowledgeTicket || location.pathname !== "/models" || !organization) return;
  const profile = data.profiles[s.ref];
  const active = activeInventoryModel(s);
  const disabled = s.protection === "Disabled";
  const configurable = s.rights.includes("configure-model") && s.version && !disabled;
  const head = row(s.ref,[s.destination,s.protection,s.seen && "Last discovery " + when(s.seen)].filter(Boolean).join(" · "),
    disabled ? "Disabled" : s.issue ? "Refresh failed" : s.seen ? "Inventory saved" : "Awaiting discovery",disabled || !!s.issue);
  if (s.issue) button(head,"Review error",() => showIssue(s),"secondary");
  if (canTest(s)) button(head,s.seen ? "Refresh models" : "Discover models",() => act(s,"discover"),"secondary");
  const test = s.inferenceTest;
  const metrics = document.createElement("div");
  metrics.className = "modelStats";
  for (const [label,value] of [["Discovered",s.models.length],["Selected model",s.activeModel || "None"],
      ["Last inference test",test ? (test.ok ? "Passed" : "Failed") : "Not tested"]]) {
    const card = document.createElement("div");
    card.innerHTML = "<small>" + label + "</small><b>" + escapeText(value) + "</b>";
    metrics.append(card);
  }
  content.append(metrics);
  if (s.activeModel && !active) row("Selected model unavailable","Select another model to use this provider.","Action needed",true);
  if (active) {
    const detail = test ? [when(test.at),test.elapsed+" ms",test.tokens != null && test.tokens + " tokens",test.hint].filter(Boolean).join(" · ") :
      "Inventory discovery does not verify chat support.";
    const actions = row("Inference",detail);
    if (profile && s.rights.includes("inference") && !disabled) button(actions,"Test inference",() => {
      modal("Test inference","<b>" + escapeText(active.id) + "</b><p>Send one request to " +
        escapeText(s.destination) + ". Provider charges may apply. No database context or custom instructions are sent.</p>" +
        "<pre>Reply with OK.</pre><small>Maximum completion · 32 tokens</small>");
      button(body,"Send one request",async () => {
        const result = await request("knowledge/check",{ref:s.ref,version:profile.version,model:active.id,
          revision:s.revision,credential:s.version,confirm:true});
        dialog.close();
        await refresh();
        $("#notice").textContent = result.ok ? "Model returned a text response." : result.hint;
      });
    });
  }
  if (!s.seen) return;
  const tools = document.createElement("div");
  tools.className = "tools";
  tools.innerHTML = '<b>Model inventory</b><input type="search" placeholder="Search models" aria-label="Search models">';
  content.append(tools);
  const list = document.createElement("div");
  list.className = "modelList";
  content.append(list);
  function paint(query) {
    list.replaceChildren();
    for (const m of s.models.filter(m => m.id.toLowerCase().includes(query.toLowerCase()))) {
      const meta = [m.owned_by, m.context_window && m.context_window.toLocaleString()+" context tokens",
        (m.max_completion_tokens || m.max_output_tokens) && (m.max_completion_tokens || m.max_output_tokens).toLocaleString()+" max output tokens"].filter(Boolean);
      const el = row(m.id,meta.join(" · ") || "",m.active === false ? "Unavailable" : active === m ? "Selected" : "",m.active === false);
      list.append(el);
      if (configurable && m.active !== false)
        button(el,active === m ? "Edit profile" : "Configure",() => configureModel(s,m,profile,data.adapters),"secondary");
    }
    if (!list.childElementCount) list.append(row(query ? "No matching models" : "No models returned",""));
  }
  tools.querySelector("input").oninput = e => paint(e.target.value);
  paint("");
}

function configureModel(s,m,profile,adapters) {
  modal("Configure model","<b>" + escapeText(m.id) + "</b><p>One selected model per provider. Saving updates the knowledge workflow without making an inference request.</p>");
  const adapter = choices(body,"Protocol",adapters.map(a => [a,a]));
  if (profile) adapter.value = profile.adapter;
  const fields = document.createElement("div");
  const max = Math.min(4096,m.max_completion_tokens || m.max_output_tokens || 4096);
  fields.innerHTML = '<label>Additional system instructions<textarea id="prompt" rows="4" maxlength="3000"></textarea></label>' +
    '<label>Maximum completion tokens<input type="number" id="limit" min="128" max="'+max+'"></label>';
  body.append(fields);
  $("#prompt").value = profile?.prompt || "";
  $("#limit").value = Math.min(max,profile?.output_limit || 1024);
  button(body,"Save profile",async () => {
    if (!$("#limit").value || !$("#limit").checkValidity()) throw Error("Enter a limit between 128 and "+max+".");
    await request("knowledge/model",{ref:s.ref,adapter:adapter.value,model:m.id,
      output_limit:Number($("#limit").value),prompt:$("#prompt").value});
    dialog.close();
    await refresh();
  });
}
