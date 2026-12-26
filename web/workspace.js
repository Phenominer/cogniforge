"use strict";
const $ = selector => document.querySelector(selector);
const dialog = $("dialog"), body = $("#body"), content = $("#content");
let account = {}, connectionPage = location.pathname === "/connections";
let key = "", sources = [], tab = "Sources", organization = "";
const icon = '<svg aria-hidden="true"><use href="#database"/></svg>';
const escapeText = value => String(value).replaceAll("&","&amp;").replaceAll("<","&lt;")
  .replaceAll(">","&gt;").replaceAll('"',"&quot;");
const when = seconds => new Date(seconds * 1000).toLocaleString();
const entries = source => Object.entries(source.fields || {});
const pending = source => entries(source).filter(([,f]) => !f.label).length;

async function request(path, payload) {
  const response = await fetch("/api/" + path, {
    method:payload ? "POST" : "GET",
    headers:{Authorization:"Bearer " + key, "Content-Type":"application/json"},
    body:payload ? JSON.stringify(payload) : undefined
  });
  if (response.status === 401) {
    if (path === "team/login") throw Error((await response.json()).detail);
    if (organization) reset();
    else key = "";
    throw Error("Check your organization key and sign in again.");
  }
  const data = await response.json();
  if (!response.ok) throw Error(data.detail || data.error?.message || "Organization unavailable.");
  return data;
}

function button(parent, text, handler, style="") {
  const el = document.createElement("button");
  el.textContent = text;
  el.className = style;
  el.onclick = async () => {
    el.disabled = true;
    try { await handler(); }
    catch (error) { $(dialog.open ? "#error" : "#notice").textContent = error.message; }
    finally { el.disabled = false; }
  };
  parent.append(el);
  return el;
}

function modal(title, markup) {
  dialog.querySelector("h2").textContent = title;
  $("#error").textContent = "";
  body.innerHTML = markup;
  if (!dialog.open) dialog.showModal();
}
$("#close").onclick = () => dialog.close();
dialog.onclose = () => body.replaceChildren();

function reset() {
  account = {};
  searchTerm = "";
  connectionFilter = "All";
  key = organization = "";
  sources = [];
  tab = "Sources";
  dialog.close();
  render();
}

function keySignIn(next) {
  modal("Open your workspace", '<p>Paste the bearer key shown by create-key. You can paste the whole Bearer key line.</p><label>Bearer key<input type="password" autocomplete="off" placeholder="cf-demo-…" id="key"></label><small>The organization ID and Key ID cannot sign you in.</small>');
  const input = $("#key");
  const submit = button(body, "Continue", async () => {
    const pasted = input.value.trim();
    input.value = "";
    const matches = pasted.match(/cf-demo-[A-Za-z0-9_-]{43}(?=$|\s|PS\s+[A-Za-z]:\\)/g);
    if (matches?.length !== 1) throw Error("Paste one complete bearer key starting with cf-demo- (51 characters).");
    key = matches[0];
    const active = key;
    const org = await request("organization");
    const [data,profile] = await Promise.all([request("data"),request("data/account")]);
    if (active !== key || !dialog.open) return;
    organization = org.name;
    account = profile;
    sources = data;
    render();
    if (next) next();
    else dialog.close();
  });
  input.onkeydown = e => { if (e.key === "Enter") submit.click(); };
  input.focus();
}

async function refresh() {
  const active = key;
  const [data,profile] = await Promise.all([request("data"),request("data/account")]);
  if (key !== active) return;
  account = profile;
  sources = data;
  render();
}

async function act(source, action, extra={}) {
  let result;
  try {
    result = await request("data/" + action, {
      ref:source.ref, revision:source.revision || 0, ...extra
    });
  } catch (error) {
    if (action !== "discover" || !error.message.startsWith("Discovery failed [")) throw error;
    dialog.close();
    tab = "Sources";
    await refresh();
    const updated = sources.find(s => s.ref === source.ref);
    if (updated?.issue) showIssue(updated);
    else $("#notice").textContent = error.message;
    return;
  }
  dialog.close();
  await refresh();
  $("#notice").textContent = result.event;
}

function connect() {
  if (!organization) return signIn(connect);
  const options = sources.filter(s => s.protection !== "Disabled" && (s.agent || s.rights.includes("discover")));
  modal("Connect data", "<p>Choose an approved source. Discovery reads metadata only.</p>");
  button(body,"Open Connections",() => { dialog.close(); navigate(true); },"secondary");
  if (!options.length) {
    body.append("No references available. An organization operator must register a source and grant access first.");
    return;
  }
  for (const mode of [false,true]) {
    const group = options.filter(s => s.agent === mode);
    if (!group.length) continue;
    const heading = document.createElement("h3");
    heading.textContent = mode ? "Private agent" : "Direct connection";
    body.append(heading);
    for (const s of group) button(body, s.kind + "  ·  " + s.ref, () => {
      modal(s.ref, '<p>' + escapeText(s.kind) + ' · ' + (mode ? "Private agent" : "Direct connection") + '</p>');
      if (mode) {
        body.append("Run the private agent on the source host to send a metadata snapshot. Refresh here after it finishes.");
        button(body,"Refresh status",async () => { await refresh(); dialog.close(); });
      } else {
        body.append([s.destination,s.protection,"Metadata only"].filter(Boolean).join(" · "));
        button(body,"Run discovery",() => act(s,"discover"));
      }
    },"secondary");
  }
}

function bulkReview(source) {
  const pendingFields = entries(source).filter(([,f]) => !f.label);
  const counts = new Map(), tables = new Set();
  for (const [,f] of pendingFields) {
    counts.set(f.suggested,(counts.get(f.suggested) || 0)+1);
    tables.add(f.group);
  }
  modal("Bulk review · " + source.ref,
    '<p>Suggestions use column names only. Check for exceptions before approving. AI sharing requires separate approval.</p>' +
    '<div class="reviewFilters"></div><input type="search" id="reviewQuery" placeholder="Find a table or column">' +
    '<div class="switches" id="reviewTools"></div><small id="reviewCount"></small><div class="fieldList" id="reviewList"></div>');
  const filters = $(".reviewFilters");
  const label = choices(filters,"Suggested classification",Array.from(counts,([name,n]) => [name,name+" ("+n+")"]));
  const table = choices(filters,"Table",[["","All tables"],...Array.from(tables).sort().map(t => [t,t])]);
  const query = $("#reviewQuery"), list = $("#reviewList"), tools = $("#reviewTools");
  const selected = new Set();
  let visible = [];
  const preview = button(body,"Preview approval",() => {
    const ids = Array.from(selected), classification = label.value;
    modal("Confirm bulk review","<p></p><div class='fieldList'></div><div class='switches'></div>");
    body.querySelector("p").textContent = "Classify "+ids.length+" fields in "+source.ref+" as "+classification+"? This does not authorize AI sharing.";
    for (const id of ids) {
      const f = source.fields[id], line = document.createElement("div");
      line.textContent = f.group+"."+f.name;
      body.querySelector(".fieldList").append(line);
    }
    const actions = body.querySelector(".switches");
    button(actions,"Back",() => {
      body.replaceChildren(...editor);
      dialog.querySelector("h2").textContent = "Bulk review · "+source.ref;
      $("#error").textContent = "";
      update();
    },"secondary");
    button(actions,"Approve "+ids.length+" as "+classification,() =>
      act(source,"approve-batch",{selected:ids,label:classification}));
  });
  const editor = Array.from(body.children);
  function update() {
    $("#reviewCount").textContent = selected.size+" selected · "+visible.length+" matching";
    preview.disabled = !selected.size;
  }
  function renderFields() {
    const q = query.value.trim().toLowerCase();
    visible = pendingFields.filter(([,f]) => f.suggested === label.value &&
      (!table.value || f.group === table.value) && (f.group+"."+f.name).toLowerCase().includes(q));
    list.replaceChildren();
    for (const [id,f] of visible) {
      const line = document.createElement("div");
      line.className = "reviewLine";
      const box = checkOption(line,f.group+"."+f.name+" · "+f.type,selected.has(id));
      box.onchange = () => { if (box.checked) selected.add(id); else selected.delete(id); update(); };
      button(line,"Review",() => review(source,id,f),"secondary");
      list.append(line);
    }
    if (!visible.length) list.append("No matches. Try another table or classification.");
    update();
  }
  button(tools,"Select matching",() => { for (const [id] of visible) selected.add(id); renderFields(); },"secondary");
  button(tools,"Clear selection",() => { selected.clear(); renderFields(); },"secondary");
  label.onchange = table.onchange = query.oninput = () => { selected.clear(); renderFields(); };
  renderFields();
}

function review(source, id, field) {
  modal("Review classification", '<p>' + escapeText(source.ref + " / " + field.group + " / " + field.name) +
    '</p><label>Classification<select id="label"><option>Public</option><option>Internal</option><option>Confidential</option><option>Restricted</option></select></label><label>Business meaning<input maxlength="120" id="meaning"></label>');
  $("#label").value = field.label || field.suggested;
  $("#meaning").value = field.meaning;
  button(body,"Approve classification",() => act(source,"approve",{
    field:id, label:$("#label").value, meaning:$("#meaning").value
  }));
}

function row(title, detail, tag="", warn=false) {
  const el = document.createElement("div");
  el.className = "row";
  el.innerHTML = "<div><b>" + escapeText(title) + "</b><p>" + escapeText(detail) + "</p></div>";
  if (tag) el.innerHTML += '<span class="tag ' + (warn ? "warn" : "") + '">' + escapeText(tag) + "</span>";
  content.append(el);
  return el;
}

function list(query="") {
  content.querySelectorAll(".row").forEach(el => el.remove());
  for (const s of sources) {
    if (s.kind === "AI" && tab === "Sources") {
      const el = row(s.ref,providerSummary(s),s.protection);
      button(el,"View models",() => openModels(s.ref),"secondary");
      continue;
    }
    if (s.kind === "AI" && (tab === "Catalog" || tab === "Reviews")) continue;
    const steward = s.rights.includes("review");
    if (tab === "Sources") {
      const total = entries(s).length;
      const info = [s.kind,s.destination,s.protection].filter(Boolean).join(" · ");
      const el = row(s.ref, info + (s.seen ? " · Last discovery " + when(s.seen) : " · Awaiting discovery"),
        s.seen ? "Revision " + s.revision : "Ready");
      if (s.seen) {
        const detail = document.createElement("small");
        detail.textContent = total + " fields · " + entries(s).filter(([,f]) => !f.meaning).length +
          " unmapped · " + pending(s) + " pending · " + s.drift.length + " changes unresolved";
        el.firstChild.append(detail);
      }
      if (s.issue) {
        button(el,"Review last error",() => showIssue(s),"secondary warn");
      } else if (s.events[0]?.event === "Discovery failed") {
        const warning = document.createElement("span");
        warning.className = "tag warn";
        warning.textContent = "Last discovery failed";
        el.append(warning);
      }
      if (s.trust) {
        const title = s.trust.pending ? "CA pending approval" : s.trust.fingerprint ? "Custom CA" :
          s.rights.includes("discover") || s.rights.includes("manage-ca") ? "Upload CA certificate" : "CA details";
        button(el,title,() => certificateSettings(s),"secondary");
      }
      if (!s.agent && s.protection !== "Disabled" && s.rights.includes("discover"))
        button(el,s.seen ? "Rediscover" : "Discover",() => act(s,"discover"),"secondary");
      for (const plan of s.plans) row(plan.plan,s.ref,plan.paused ? "Paused" : "No drift hold",plan.paused);
    }
    if (tab === "Access") row(s.ref,"Your permissions",s.rights.join(" · "));
    if (tab === "Activity") for (const e of s.events) row(e.event,s.ref + " · " + when(e.at));
    if (tab === "Reviews" && s.drift?.length) {
      const el = row(s.ref,s.drift.join(" · "),s.breaking ? "Breaking change" : "Schema drift",true);
      if (steward && !pending(s)) button(el,"Resolve drift",() => {
        modal("Resolve drift?", "<p>This clears the drift hold on all dependent plans for this source.</p>");
        button(body,"Confirm resolution",() => act(s,"resolve"));
      });
    }
    if (tab === "Reviews" && steward && pending(s)) {
      const el = row(s.ref,pending(s)+" pending fields · Review by table and suggested classification");
      button(el,"Bulk review",() => bulkReview(s));
      if (pending(s) > 25) continue;
    }
    if (tab === "Catalog" || tab === "Reviews") for (const [id,f] of entries(s)) {
      if (tab === "Reviews" && f.label) continue;
      const detail = [s.ref,f.group,f.type,f.meaning].filter(Boolean).join(" · ");
      if (!(f.name + " " + detail).toLowerCase().includes(query.toLowerCase())) continue;
      const el = row(f.name,detail,f.label || "Suggested · " + f.suggested,!f.label);
      if (steward) button(el,f.label ? "Edit" : "Review",() => review(s,id,f),"secondary");
    }
  }
  if (!content.querySelector(".row")) row(({Reviews:"No pending reviews",Activity:"No activity yet",Catalog:"No matching fields"})[tab] || "No sources assigned"," ");
}

function render() {
  $("#connect").hidden = false;
  $("#team").hidden = !account.administrator;
  $("#notice").textContent = "";
  $("#account").textContent = organization ? "Sign out" : "Sign in";
  document.title = (connectionPage ? "Connections" : "Data") + " · CogniForge";
  $("h1").textContent = connectionPage ? "Connections" : "Data connections";
  $("#connect").innerHTML = icon + (connectionPage ? "New connection" : "Connect data");
  $("#connect").onclick = connectionPage ? () => openSettings() : connect;
  for (const link of document.querySelectorAll("header a")) link.setAttribute("aria-current",String(link.pathname === location.pathname));
  if (location.pathname === "/models") {
    renderModels().catch(e => $("#notice").textContent = e.message);
    return;
  }
  if (location.pathname === "/knowledge") {
    document.title = "Knowledge · CogniForge";
    $("h1").textContent = "Knowledge";
    knowledgePage("Knowledge").catch(e => $("#notice").textContent = e.message);
    return;
  }
  if (connectionPage) return renderConnections();
  $("#context").textContent = organization || "Manage sources and explore their metadata.";
  $("nav").replaceChildren();
  for (const name of ["Sources","Catalog","Reviews","Access","Activity"]) {
    const count = sources.filter(s=>s.kind!=="AI").reduce((n,s) => n + pending(s) + Number(Boolean(s.drift?.length)),0);
    const item = button($("nav"),name === "Reviews" && count ? name + " (" + count + ")" : name,
      () => { tab = name; render(); });
    item.setAttribute("aria-current",String(tab === name));
  }
  content.replaceChildren();
  if (!organization || !sources.length) {
    content.innerHTML = '<div class="empty">' + icon + '<h2>' +
      (organization ? "No sources assigned" : "Connect your data") + '</h2><p>' +
      (organization ? "Ask your operator for access to a registered source." :
      "Sign in to explore approved databases, REST APIs and AI model catalogs.") + "</p></div>";
    button($(".empty"),organization ? "Refresh" : "Sign in to workspace",organization ? refresh : () => signIn());
    return;
  }
  content.innerHTML = '<div class="tools"></div>';
  if (tab === "Catalog") {
    $(".tools").innerHTML = '<input type="search" aria-label="Search catalog" placeholder="Search fields or sources">';
    $("input").oninput = e => list(e.target.value);
  } else $(".tools").textContent = tab === "Activity" ? "Latest 20 events per source" : tab;
  button($(".tools"),"Refresh",refresh,"secondary");
  list();
}
$("#team").onclick = () => teamPage().catch(e => $("#notice").textContent = e.message);
$("#account").onclick = async () => {
  if (!organization) return signIn();
  try { if (key.startsWith("session-")) await request("team/logout",{}); }
  finally { reset(); }
};
function navigate(toConnections, push=true) {
  connectionPage = toConnections;
  if (push) history.pushState({}, "", connectionPage ? "/connections" : "/");
  render();
}
for (const link of document.querySelectorAll("header a")) link.onclick = event => {
  if (event.ctrlKey || event.metaKey) return;
  event.preventDefault();
  if (link.pathname === "/knowledge" || link.pathname === "/models") {
    history.pushState({}, "", link.pathname);
    navigate(false,false);
    return;
  }
  navigate(link.pathname === "/connections");
};
window.onpopstate = () => { dialog.close(); navigate(location.pathname === "/connections",false); };
render();
