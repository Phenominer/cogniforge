"use strict";

function entityMap(item, source) {
  const entities = structuredClone(item.result.entities);
  const draft = item.status === "draft";
  const edit = draft && source.rights.includes("curate");
  const publish = draft && source.rights.includes("publish-knowledge");
  let selected = 0, dirty = false;
  modal("Entity map",'<div id="mapInfo"></div><div class="mapLayout">' +
    '<div class="directory"><input type="search" id="entitySearch" placeholder="Find an entity or field" aria-label="Find an entity or field"><div id="entityList"></div></div>' +
    '<div class="mapStage"><div id="focus"></div><div id="branches"></div></div>' +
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
        const response = await request("knowledge/edit",{ref:item.ref,id:item.id,version:item.version,proposal:{entities}});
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
    draw();
    inspect.scrollTop = 0;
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
  function draw() {
    directory();
    const entity = entities[selected];
    $("#focus").textContent = entity.name;
    const branches = $("#branches");
    branches.replaceChildren();
    function branch(label,name,index) {
      const entry = document.createElement("div");
      entry.className = "branch";
      const verb = document.createElement("small");
      verb.textContent = label;
      entry.append(verb);
      if (index === undefined) {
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
    for (const i of entity.fields) branch("field",item.fields[i].name);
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
      const target = choices(inspect,"Related entity",entities.filter(e => e!==entity).map(e => [e.name,e.name]));
      inspect.insertAdjacentHTML("beforeend",'<label>Relationship<input id="verb" maxlength="100" placeholder="Relationship name"></label>');
      button(inspect,"Add relationship",() => {
        const relation = $("#verb").value.trim();
        if (!relation || entity.links.some(l => l.target===target.value && l.relation===relation))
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
