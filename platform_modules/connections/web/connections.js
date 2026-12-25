"use strict";

let connectionFilter = "All", searchTerm = "";
const isDatabase = kind => ["PostgreSQL","MySQL"].includes(kind);
const canTest = s => !s.agent && s.protection !== "Disabled" && s.rights.includes("discover");
const canEdit = s => s.endpoint && s.rights.includes("manage");
const testStatus = s => s.agent ? "Private agent" : s.protection === "Disabled" ? "Disabled" :
  !s.test ? "Untested" : s.test.failure ? "Needs attention" : "Passed";

function renderConnections() {
  $("#context").textContent = organization ? organization + " · " + account.label :
    "Set up sources, verify access and resolve connection errors.";
  const nav = $("nav");
  nav.replaceChildren();
  content.replaceChildren();
  if (!organization) {
    content.innerHTML = '<div class="empty">' + icon + '<h2>Open Connections</h2><p>Sign in to manage the connections available to your account.</p></div>';
    button($(".empty"),"Sign in to workspace",() => signIn());
    return;
  }
  for (const name of ["All","Passed","Needs attention","Untested","Activity"]) {
    const count = sources.filter(s => name === "All" || testStatus(s) === name).length;
    const item = button(nav,name === "Activity" ? name : name + "  " + count,() => {
      connectionFilter = name;
      render();
    });
    item.setAttribute("aria-current",String(name === connectionFilter));
  }
  content.innerHTML = '<div class="tools"><input id="findConnection" type="search" placeholder="Search connections" aria-label="Search connections"></div><div id="connections"></div>';
  button($(".tools"),"Refresh",refresh,"secondary");
  $("#findConnection").value = searchTerm;
  $("#findConnection").oninput = e => { searchTerm = e.target.value; paintConnections(); };
  paintConnections();
}

function paintConnections() {
  const panel = $("#connections");
  panel.replaceChildren();
  const filtered = sources.filter(s => [s.ref,s.kind,s.destination].join(" ").toLowerCase().includes(searchTerm.toLowerCase()));
  if (connectionFilter === "Activity") {
    const events = filtered.flatMap(s => s.events.map(e => ({...e,ref:s.ref}))).sort((a,b) => b.at-a.at);
    for (const e of events) {
      const item = document.createElement("div");
      item.className = "row";
      item.innerHTML = "<div><b>" + escapeText(e.ref) + "</b><p>" + escapeText(e.event) + "</p></div><small>" + when(e.at) + "</small>";
      panel.append(item);
    }
  } else for (const s of filtered) {
    const status = testStatus(s);
    if (connectionFilter !== "All" && connectionFilter !== status) continue;
    const el = document.createElement("article");
    const badge = status === "Passed" ? "pass" : status === "Needs attention" ? "warn" : "";
    const info = [s.kind,s.destination,s.protection].filter(Boolean).join(" · ");
    el.innerHTML = '<div class="connectionLine"><div class="connectionIcon">' + icon + '</div><div class="summary"><h3>' +
      escapeText(s.ref) + '</h3><p>' + escapeText(info) + '</p></div><span class="tag ' + badge + '">' + status +
      '</span></div><div class="actions"></div>';
    const actions = el.querySelector(".actions");
    const stamp = document.createElement("small");
    stamp.textContent = s.test ? "Last test " + when(s.test.checked) + " · " + s.test.elapsed + " ms" :
      s.agent ? "Run the agent on its host" : s.protection === "Disabled" ? "Credential disabled" : "No current test result";
    actions.append(stamp);
    if (s.kind === "AI") button(actions,"View models",() => openModels(s.ref),"secondary");
    if (s.test?.failure) button(actions,"View error",() => showIssue(s,true),"secondary warn");
    if (s.trust) button(actions,s.trust.pending ? "CA pending approval" : s.trust.fingerprint ? "Custom CA" :
      canTest(s) || s.rights.includes("manage-ca") ? "Upload CA certificate" : "CA details",() => certificateSettings(s),"secondary");
    if (canEdit(s)) button(actions,"Edit credentials",() => openSettings(s),"secondary");
    if (canTest(s)) button(actions,"Test connection",() => testConnection(s));
    panel.append(el);
  }
  if (!panel.childElementCount) {
    panel.innerHTML = '<div class="empty">' + icon + '<h2>' + (sources.length ? "No matching results" : "No connections yet") +
      '</h2><p>' + (sources.length ? "Choose another filter or clear your search." : "Add a source or request access from your operator.") + '</p></div>';
  }
}

async function testConnection(source) {
  const session = key;
  $("#notice").textContent = "Testing " + source.ref + "…";
  const result = await request("data/connections/test",{ref:source.ref});
  if (key !== session) return;
  await refresh();
  const s = sources.find(item => item.ref === source.ref);
  if (!s || !connectionPage || key !== session) return;
  if (result.failure) return showIssue({...s,test:result},true);
  modal("Connection successful","<b>" + escapeText(s.ref) + "</b><p>" +
    (isDatabase(s.kind) ? "Login verified. No catalog query was run." :
    "Source check passed. No catalog snapshot was saved.") + "</p><small>" +
    when(result.checked) + " · " + result.elapsed + " ms</small>");
  button(body,"Done",() => dialog.close());
  button(body,"Open data workspace",() => {dialog.close();tab="Sources";navigate(false);},"secondary");
}

function showIssue(source, test=false) {
  const {reason,hint,incident} = test ? source.test.failure : source.issue;
  const titles = {
    tls_trust:"Certificate verification failed",tls_hostname:"Hostname mismatch",tls_driver:"Certificate compatibility issue",
    tls:"TLS connection failed",authentication:"Database sign-in failed",authorization:"Login denied",
    timeout:"Connection timed out",network_policy:"Network access denied",dns:"Hostname could not be resolved",
    refused:"Connection refused",database:"Database unavailable",permissions:"Metadata access denied",
    vault:"Credential unavailable",driver:"Driver unavailable",field_limit:"Too many fields",
    duplicate_fields:"Duplicate field names",capacity:"Connection limit reached",http:"Endpoint returned an error",
    disconnected:"Connection interrupted",postgres_connect:"PostgreSQL login failed",server_rejected:"Server rejected the connection"
  };
  modal(titles[reason] || (test ? "Connection test failed" : "Discovery failed"),
    "<b>" + escapeText([source.ref,source.destination].filter(Boolean).join(" · ")) +
    "</b><p>" + escapeText(hint) + "</p><small>Reference " + escapeText(incident) + "</small>");
  if (reason === "tls_trust" && source.trust) {
    if (source.destination.includes("ondigitalocean.com")) body.append("Download this cluster’s CA from DigitalOcean → Connection Details → verify-full.");
    button(body,source.trust.pending ? "CA pending approval" : source.trust.fingerprint ? "Review or replace CA" :
      canTest(source) || source.rights.includes("manage-ca") ? "Upload CA certificate" : "CA details",() => certificateSettings(source));
  }
  if (["authentication","authorization","database","http","vault"].includes(reason)) {
    if (canEdit(source)) button(body,"Edit credentials",() => openSettings(source));
    else body.append("Ask a connection manager to check the saved credentials and database selection.");
  }
  if (["timeout","network_policy","dns","refused","tls_hostname","protocol"].includes(reason)) {
    body.append("Compare the host and port with your provider’s settings. Check the trusted network list. Use a new connection for a different destination.");
    if (account.create) button(body,"New connection",() => openSettings());
  }
  if (canTest(source)) button(body,test ? "Retry test" : "Retry discovery",() =>
    test ? testConnection(source) : act(source,"discover"),"secondary");
  button(body,"View activity",() => { dialog.close(); connectionFilter = "Activity"; navigate(true); },"secondary");
}

function openSettings(source=null) {
  if (!organization) return signIn(() => openSettings());
  if (!source && !account.create) {
    modal("New connection","<p>Your account can use assigned sources. Creating connections requires operator approval.</p><p>On the gateway computer, open Connection Access and grant creation access to " + escapeText(account.label) + ". Then refresh.</p>");
    button(body,"Refresh permissions",async () => {await refresh();openSettings();});
    return;
  }
  modal(source ? "Edit credentials" : "New connection",
    '<label>Connector<select id="kind"><option>PostgreSQL</option><option>MySQL</option><option value="AI">AI model inventory</option><option>OpenAPI</option></select></label>' +
    '<label>Connection name<input id="ref" maxlength="64" placeholder="Production reporting"></label><div id="settings"></div>' +
    '<small id="policy"></small>');
  const kind = $("#kind"), ref = $("#ref");
  if (source) {
    kind.value = source.kind;
    ref.value = source.ref;
    ref.disabled = kind.disabled = true;
  }
  function fields() {
    const db = isDatabase(kind.value);
    $("#settings").innerHTML = db ?
      '<div class="host"><label>Host<input id="host" placeholder="db.example.com"></label><label>Port<input id="port" type="number" min="1" max="65535"></label></div>' +
      '<label>Database name<input id="databaseName" autocomplete="off" placeholder="Application database"></label><label>Read-only username<input id="username" autocomplete="off"></label>' :
      '<label>HTTPS metadata endpoint<input id="endpoint" type="url" placeholder="https://provider.example/v1/models"></label>';
    $("#settings").insertAdjacentHTML("beforeend",'<label>' + (db ? "Password" : "Bearer token") +
      '<input id="secret" type="password" autocomplete="new-password"></label>');
    if (db) {
      $("#port").value = kind.value === "PostgreSQL" ? 5432 : 3306;
      if (source) {
        const [host,port] = source.endpoint.split(":");
        $("#host").value = host;
        $("#port").value = port;
        const editable = source.rights.includes("manage-host");
        $("#host").disabled = $("#port").disabled = !editable;
        const note = document.createElement("small");
        $("#settings .host").after(note);
        note.textContent = editable ? "Changing the endpoint requires fresh credentials." :
          "To unlock these fields, open Connection Access → Change host and port · " + source.ref + " → Allow, then refresh.";
        $("#host").oninput = $("#port").oninput = () => { $("#secret").value = ""; };
      }
    } else if (source) {
      $("#endpoint").value = source.endpoint;
      $("#endpoint").disabled = true;
    }
    $("#policy").textContent = "Encrypted on the Windows gateway. Saving makes no external request. " +
      (source ? "Re-enter all credentials. Existing access grants stay in place." :
      "You can view, test, discover and manage this connection" + (kind.value === "PostgreSQL" ? " and its CA." : ".")) +
      (db ? " TLS verification is required." : " Testing sends a GET to this endpoint.");
  }
  kind.onchange = fields;
  fields();
  button(body, source ? "Save credentials" : "Save connection",async () => {
    const values = {ref:ref.value.trim(),kind:kind.value,secret:$("#secret").value,version:source?.version || 0};
    if (isDatabase(kind.value)) Object.assign(values,{host:$("#host").value.trim(),port:Number($("#port").value),
      username:$("#username").value.trim(),database:$("#databaseName").value.trim()});
    else values.url = $("#endpoint").value.trim();
    if (!values.ref || !values.secret) throw Error("Enter a connection name and credential.");
    if (source && isDatabase(kind.value)) {
      const destination = values.host + ":" + values.port;
      if (source.endpoint !== destination) {
        if (!confirm("Change " + source.ref + " from " + source.endpoint + " to " + destination +
          "?\n\nExisting users keep their access. The current catalog, custom CA, pending CA and test status will be cleared. History stays available. Dependent plans pause until rediscovery and review. No external request will be made.")) return;
        values.confirm_destination = destination;
      }
    }
    const session = key;
    $("#secret").value = "";
    await request("data/connections/save",values);
    if (key !== session) return;
    dialog.close();
    searchTerm = "";
    connectionFilter = "All";
    await refresh();
    navigate(true);
    $("#notice").textContent = values.ref + " saved. Test the connection when ready.";
  });
}
