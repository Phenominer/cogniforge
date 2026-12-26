"use strict";

async function graphSearchPanel(source, data, ticket) {
  const ref = source.ref;
  const call = (action, input={}) => request("graph/" + action, {ref,...input});
  const operator = source.rights.includes("publish-knowledge");
  const status = await call("status");
  if (ticket !== knowledgeTicket || location.pathname !== "/knowledge" || !organization) return;
  const refresh = () => knowledgePage("Knowledge");
  if (!status.enabled) {
    if (operator) {
      const opt = row(ref + " · Local search","Index the latest publication on this computer. Only Public and Internal fields qualify. Review definitions separately.");
      button(opt,"Enable search",async () => { await call("enable"); await refresh(); },"secondary");
    }
    return;
  }
  const section = document.createElement("section");
  section.className = "graphSearch";
  content.append(section);
  const heading = document.createElement("h2");
  heading.textContent = "Metadata search · " + ref;
  section.append(heading);
  const guide = document.createElement("p");
  guide.textContent = "Search published names, definitions and relationships. For live counts and calculations, use Database chat.";
  section.append(guide);
  const chat = content.querySelector(".databaseChat");
  const selector = chat?.querySelector("select");
  if (selector && Array.from(selector.options).some(option => option.value === ref)) {
    button(section,"Open Database chat",() => {
      if (selector.value !== ref) {
        selector.value = ref;
        selector.dispatchEvent(new Event("change"));
      }
      chat.scrollIntoView({block:"start"});
      chat.querySelector("input").focus({preventScroll:true});
    },"secondary");
  } else {
    guide.append(source.agent ? " Live chat requires a direct connection." :
      !source.rights.includes("query-data") ? " Your account needs the Run live read-only analytics permission for this source." :
      " A current published graph is required for this source.");
  }
  const info = document.createElement("p");
  const describe = state => {
    info.textContent = state.error ? "Index failed · " + state.error + " · Automatic retry scheduled" :
      state.pending ? "Index update pending" : !state.documents ?
      "No searchable fields. Create and publish a local graph with current Public or Internal fields. If classifications changed, create a new draft." :
      "Updated " + when(state.updated) + " · " + state.embedded +
        " embeddings created · Last update took " + state.lag + "s";
  };
  describe(status);
  section.append(info);
  const controls = document.createElement("div");
  controls.className = "graphActions";
  section.append(controls);
  button(controls,"Refresh",refresh,"secondary");
  if (operator) {
    button(controls,"Review definitions",async () => {
      const options = await call("options");
      if (!options.build) throw Error("Publish a graph first.");
      modal("Review search text","<p>Check only definitions and relationships safe for local search. Leave out sensitive content, examples, records and instructions. Saving replaces this publication’s selection.</p>");
      const list = document.createElement("div");
      list.className = "fieldList";
      body.append(list);
      const boxes = Object.entries(options.texts).map(([id,text]) => {
        const label = document.createElement("label");
        const box = document.createElement("input");
        box.type = "checkbox";
        box.checked = options.reviewed.includes(id);
        label.append(box,text);
        list.append(label);
        return [id,box];
      });
      if (!boxes.length) list.append("No eligible definitions or relationships.");
      button(body,"Save review",async () => {
        await call("review",{build:options.build,reviewed:boxes.filter(([,box]) => box.checked).map(([id]) => id)});
        dialog.close();
        await refresh();
      });
    },"secondary");
    button(controls,"Retry indexing",async () => { await call("retry"); await refresh(); },"secondary");
    button(controls,"Disable search",async () => { await call("disable"); await refresh(); },"secondary");
  }
  const form = document.createElement("div");
  form.className = "graphActions";
  section.append(form);
  const input = document.createElement("input");
  input.type = "search";
  input.placeholder = "How are users connected to organizations?";
  input.setAttribute("aria-label","Search approved knowledge in " + ref);
  input.maxLength = 400;
  form.append(input);
  const results = document.createElement("div");
  results.setAttribute("aria-live","polite");
  section.append(results);
  let serial = 0;
  function render(result) {
    results.replaceChildren();
    const add = (tag,text) => {
      const el = document.createElement(tag);
      el.textContent = text;
      results.append(el);
      return el;
    };
    const numbers = new Map(result.evidence.map((d,i) => [d.id,i+1]));
    if (result.answer.length) {
      add("h3","Published evidence");
      for (const a of result.answer) add("p",a.text + " [" + numbers.get(a.citation) + "]");
    } else add("p","No confirmed answer. Try a specific table, field or relationship.");
    add("small",result.evidence.length + " excerpts · " + result.elapsed_ms + " ms");
    for (const [i,d] of result.evidence.entries()) {
      const card = add("article","");
      const label = document.createElement("b");
      label.textContent = "[" + (i+1) + "] " + d.source + " · Schema " + d.revision + " · Graph " +
        d.publication.slice(0,8) + " v" + d.version + " · " + d.kind;
      const text = document.createElement("p");
      text.textContent = d.content;
      card.append(label,text);
      const graph = data.builds.find(g => g.id === d.publication);
      if (graph) button(card,"View graph",() => entityMap(graph,source),"secondary");
    }
  }
  const submit = button(form,"Search",async () => {
    const turn = ++serial;
    results.replaceChildren();
    const result = await call("search",{question:input.value.trim()});
    if (serial === turn) render(result);
  });
  input.onkeydown = event => { if (event.key === "Enter") submit.click(); };
  input.oninput = () => { serial++; results.replaceChildren(); };
  if (status.pending) {
    submit.disabled = true;
    const poll = async () => {
      if (!section.isConnected || ticket !== knowledgeTicket) return;
      try {
        const current = await call("status");
        if (!current.enabled) return section.remove();
        describe(current);
        submit.disabled = current.pending;
        if (current.pending) setTimeout(poll,current.error ? 15000 : 2500);
      } catch {
        info.textContent = "Status unavailable. Refresh to check access.";
      }
    };
    setTimeout(poll,2500);
  }
  if (status.external && source.rights.includes("export-metadata")) {
    const providers = sources.filter(s => s.kind === "AI" && s.rights.includes("inference") && data.profiles[s.ref]);
    if (providers.length) {
      const provider = choices(form,"Provider",providers.map(s => [s.ref,s.ref]));
      button(form,"Preview AI answer",async () => {
        const payload = {provider:provider.value,question:input.value.trim()};
        const preview = await call("preview",payload);
        if (!preview.approval) return render(preview);
        modal("Review external request","<p>Confirm the question and excerpts contain no sensitive information. One paid call to " +
          escapeText(preview.destination) + "</p><pre>" + escapeText(JSON.stringify(preview.preview,null,2)) + "</pre>");
        button(body,"Authorize one AI call",async () => {
          const result = await call("answer",{...payload,approval:preview.approval});
          dialog.close();
          render(result);
        });
      },"secondary");
    }
  }
}
