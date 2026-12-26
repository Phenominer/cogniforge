"use strict";

function entityMap(item, source) {
  const entities = structuredClone(item.result.entities);
  const draft = item.status === "draft";
  const edit = draft && source.rights.includes("curate");
  const publish = draft && source.rights.includes("publish-knowledge");
  let selected = 0, dirty = false, overview = entities.length > 1;
  modal("Knowledge graph",'<div id="mapInfo"></div><div class="mapLayout">' +
    '<div class="directory"><input type="search" id="entitySearch" placeholder="Find an entity or field" aria-label="Find an entity or field"><div id="entityList"></div></div>' +
    '<div class="mapStage"><div class="switches" id="mapModes"></div><div id="network"></div><div id="nodeView"><div id="focus"></div><div id="fieldTools"></div><div id="branches"></div></div></div>' +
    '<div id="inspector"></div></div><div class="switches" id="mapActions"></div>');
  $("#mapInfo").textContent = [item.ref,item.status,item.model,entities.length+" entities",item.fields.length+" fields",
    "Version " + (item.version+1),item.usage.total_tokens && item.usage.total_tokens+" tokens"].filter(Boolean).join(" · ");
  const inspect = $("#inspector"), list = $("#entityList"), search = $("#entitySearch");
  const toolbar = $("#mapActions");
  function actions() {
    toolbar.replaceChildren();
    if (dirty) {
      toolbar.append("Unsaved changes");
      button(toolbar,"Save draft",async () => {
        const layout = $(".mapLayout");
        layout.inert = true;
        let response;
        try {
          response = await request("knowledge/edit",{ref:item.ref,id:item.id,version:item.version,proposal:{entities}});
        } finally {
          layout.inert = false;
        }
        item.version = response.version;
        item.result.entities = structuredClone(entities);
        dirty = false;
        $("#mapInfo").textContent = item.ref + " · Draft saved · Version " + (item.version+1);
        actions();
      });
      return;
    }
    if (publish) for (const action of ["publish","reject"]) {
      button(toolbar,action === "publish" ? "Approve and publish" : "Reject",async () => {
        await request("knowledge/"+action,{ref:item.ref,id:item.id,version:item.version});
        dialog.close();
        await knowledgePage("Knowledge");
      },action === "publish" ? "secondary" : "secondary warn");
    }
  }
  function choose(index) {
    selected = index;
    overview = false;
    draw();
    inspect.scrollTop = 0;
    $(".mapStage").scrollTop = 0;
  }
  function directory() {
    list.replaceChildren();
    const q = search.value.trim().toLowerCase();
    entities.forEach((entity,i) => {
      if (!entity.name.toLowerCase().includes(q) &&
          !entity.fields.some(f => item.fields[f].name.toLowerCase().includes(q))) return;
      const el = button(list,entity.name,() => choose(i),"secondary");
      el.setAttribute("aria-current",String(i === selected));
    });
    if (!list.childElementCount) list.append("No matches");
  }
  search.oninput = directory;
  function changed() {
    dirty = true;
    actions();
    draw();
  }
  function renderNetwork() {
    const network = $("#network"), modes = $("#mapModes");
    modes.replaceChildren();
    network.replaceChildren();
    network.hidden = !overview;
    $("#nodeView").hidden = overview;
    const count = entities.reduce((n,e) => n + e.links.length,0);
    for (const [name,mode] of [["Relationships ("+count+")",true],["Entity fields",false]])
      button(modes,name,() => { overview = mode; renderNetwork(); },mode === overview ? "" : "secondary");
    if (!overview) return;
    const indices = new Map(entities.map((e,i) => [e.name,i]));
    const connected = new Set();
    const hint = document.createElement("p");
    hint.textContent = !count ? "No links yet. Select an entity to inspect its fields." +
      (edit ? " Choose a related entity and a verb in the editor to connect them." : "") :
      draft ? "Review suggested links before publishing. Name matches do not confirm database constraints." :
      "Select either end of a relationship to explore its fields.";
    network.append(hint);
    function node(parent,name) {
      const i = indices.get(name);
      const el = button(parent,name,() => choose(i),"secondary");
      el.setAttribute("aria-current",String(i === selected));
    }
    for (const entity of entities) for (const link of entity.links) {
      const edge = document.createElement("div");
      edge.className = "graphEdge";
      node(edge,entity.name);
      const label = document.createElement("span");
      label.textContent = link.relation;
      edge.append(label);
      node(edge,link.target);
      network.append(edge);
      connected.add(entity.name);
      connected.add(link.target);
    }
    if (connected.size < entities.length) {
      network.insertAdjacentHTML("beforeend","<h3>Unconnected entities</h3>");
      const loose = document.createElement("div");
      loose.className = "switches";
      for (const e of entities) if (!connected.has(e.name)) node(loose,e.name);
      network.append(loose);
    }
  }
  function draw() {
    $("#error").textContent = "";
    directory();
    renderNetwork();
    const entity = entities[selected];
    $("#focus").textContent = entity.name;
    const tools = $("#fieldTools"), picked = new Set();
    tools.replaceChildren();
    const others = entities.filter(e => e !== entity);
    if (edit && entity.fields.length > 1) {
      tools.innerHTML = '<small>Select fields below to create an entity or move them. Keep at least one field here.</small>' +
        '<div class="switches"><input id="newEntity" aria-label="New entity name" placeholder="New entity name" maxlength="128"></div>';
      function transfer(destination) {
        if (!picked.size || picked.size === entity.fields.length)
          throw Error("Select one or more fields and leave at least one in the original entity.");
        if (!destination) {
          const name = $("#newEntity").value.trim();
          if (!name || entities.some(e => e.name.toLowerCase() === name.toLowerCase()))
            throw Error("Choose a unique entity name.");
          destination = {name,meaning:"",fields:[],links:[]};
          entities.push(destination);
        }
        destination.fields.push(...picked);
        entity.fields = entity.fields.filter(i => !picked.has(i));
        selected = entities.indexOf(destination);
        changed();
        inspect.scrollTop = 0;
      }
      button($("#fieldTools .switches"),"Create entity",() => transfer());
      if (others.length) {
        const destination = choices(tools,"Move selected fields to",others.map(e => [e.name,e.name]));
        button(tools,"Move fields",() => transfer(others.find(e => e.name === destination.value)),"secondary");
      }
    }
    const branches = $("#branches");
    branches.replaceChildren();
    function branch(label,name,index,fieldId) {
      const entry = document.createElement("div");
      entry.className = "branch";
      const verb = document.createElement("small");
      verb.textContent = label;
      entry.append(verb);
      if (fieldId !== undefined && edit && entity.fields.length > 1) {
        const box = checkOption(entry,name,false);
        box.title = item.fields[fieldId].group + "." + name;
        box.onchange = () => box.checked ? picked.add(fieldId) : picked.delete(fieldId);
      } else if (index === undefined) {
        const field = document.createElement("span");
        field.textContent = name;
        entry.append(field);
      } else button(entry,name,() => choose(index),"secondary");
      branches.append(entry);
    }
    for (const link of entity.links)
      branch("→ " + link.relation,link.target,entities.findIndex(e => e.name === link.target));
    entities.forEach((other,i) => {
      if (i !== selected) for (const link of other.links)
        if (link.target === entity.name) branch("← " + link.relation,other.name,i);
    });
    for (const i of entity.fields) branch(item.fields[i].label || "Unreviewed",item.fields[i].name,undefined,i);
    inspect.replaceChildren();
    const heading = document.createElement("h3");
    heading.textContent = entity.name;
    inspect.append(heading);
    if (edit) {
      inspect.insertAdjacentHTML("beforeend",'<label>Entity name<input id="editEntity" maxlength="128"></label>' +
        '<label>Business meaning<textarea id="definition" rows="3" maxlength="500"></textarea></label>');
      $("#editEntity").value = entity.name;
      $("#definition").value = entity.meaning;
      button(inspect,"Apply details",() => {
        const name = $("#editEntity").value.trim();
        if (!name || entities.some(e => e !== entity && e.name.toLowerCase() === name.toLowerCase()))
          throw Error("Choose a unique entity name.");
        for (const node of entities) for (const link of node.links)
          if (link.target === entity.name) link.target = name;
        entity.name = name;
        entity.meaning = $("#definition").value.trim();
        changed();
      },"secondary");
    } else inspect.append(entity.meaning || "No business definition yet.");
    inspect.insertAdjacentHTML("beforeend","<b>Outgoing relationships</b>");
    if (!entity.links.length) inspect.append("No outgoing links.");
    entity.links.forEach((link,i) => {
      const line = document.createElement("div");
      line.textContent = link.relation + " → " + link.target;
      if (edit) button(line,"Remove link",() => {entity.links.splice(i,1);changed();},"secondary");
      inspect.append(line);
    });
    if (edit && entities.length > 1) {
      const target = choices(inspect,"Related entity",others.map(e => [e.name,e.name]));
      inspect.insertAdjacentHTML("beforeend",'<label>Relationship<input id="verb" maxlength="100" placeholder="Choose below or type a name"></label><div class="switches" id="verbs"></div>');
      for (const verb of ["belongs to","contains","references","owns"])
        button($("#verbs"),verb,() => { $("#verb").value = verb; },"secondary");
      button(inspect,"Add relationship",() => {
        const relation = $("#verb").value.trim();
        if (entity.links.length >= 32) throw Error("Each entity supports up to 32 outgoing relationships.");
        if (!relation || entity.links.some(l => l.target===target.value && l.relation.trim().toLowerCase()===relation.toLowerCase()))
          throw Error("Choose a distinct, named relationship.");
        entity.links.push({target:target.value,relation});
        changed();
      },"secondary");
    }
    const details = document.createElement("details");
    details.innerHTML = "<summary>Source fields ("+entity.fields.length+")</summary>";
    for (const i of entity.fields) {
      const f = item.fields[i];
      const p = document.createElement("p");
      p.textContent = f.group+"."+f.name+" · "+(f.label || "Unreviewed");
      details.append(p);
    }
    inspect.append(details);
  }
  actions();
  draw();
}
