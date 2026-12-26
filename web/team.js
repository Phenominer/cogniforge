"use strict";

function signIn(next, mode="login") {
  if (mode === "key") return keySignIn(next);
  const join = mode === "join";
  modal(join ? "Join with invitation" : "Sign in",
    '<label>Email<input id="email" type="email" autocomplete="username"></label>' +
    (join ? '<label>Invitation code<input type="password" id="code" autocomplete="off"></label><small>For the first owner, use Invite organization owner in Connection Access.</small>' : "") +
    '<label>' + (join ? "Choose a password · 15+ characters" : "Password") +
    '<input id="pass" type="password" autocomplete="' + (join ? "new-password" : "current-password") + '"></label>');
  const submit = button(body,join ? "Activate account" : "Sign in",async () => {
    const input = $("#pass");
    const payload = {email:$("#email").value,password:input.value,code:join ? $("#code").value : ""};
    input.value = "";
    const result = await request("team/login",payload);
    if (!dialog.open || !input.isConnected) return;
    key = result.token;
    const org = await request("organization");
    organization = org.name;
    await refresh();
    if (next) next();
    else dialog.close();
  });
  $("#pass").onkeydown = e => { if (e.key === "Enter") submit.click(); };
  button(body,join ? "Back to sign in" : "Join with invitation",() => signIn(next,join ? "login" : "join"),"secondary");
  button(body,"Use a service key",() => keySignIn(next),"secondary");
  $("#email").focus();
}

function checkOption(parent,label,checked) {
  const line = document.createElement("label");
  line.className = "choice";
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = checked;
  line.append(box,document.createTextNode(label));
  parent.append(line);
  return box;
}

async function teamPage(section="Members") {
  const data = await request("team");
  if (!account.administrator) return;
  modal("Team access",'<div class="switches"></div>');
  for (const page of ["Members","Roles","History"])
    button($(".switches"),page,() => teamPage(page),page === section ? "" : "secondary");
  async function save(action,input) {
    const result = await request("team/" + action,input);
    if (!result.code) return teamPage(section);
    modal("Invitation ready","<p>Share this single-use code privately with the intended recipient. It expires in 24 hours. No email was sent.</p><pre>" +
      escapeText(result.code) + "</pre>");
    button(body,"Done",() => teamPage());
  }
  function editMember(member) {
    modal(member ? member.email : "Invite member",member ? "" :
      '<label>Email<input id="inviteEmail" type="email"></label>');
    body.append("Roles");
    const roles = data.roles.map(r => [r.id,checkOption(body,r.name,member?.roles.includes(r.id))]);
    if (!roles.length) body.append("No roles yet. A new member starts without access.");
    const active = member && checkOption(body,"Account enabled",!!member.active);
    button(body,member ? "Save access" : "Create invitation",() => save(member ? "update" : "invite",{
      id:member?.id,name:member?.email || $("#inviteEmail").value,active:active ? active.checked : true,
      roles:roles.filter(([,box]) => box.checked).map(([id]) => id)
    }));
    if (member && !member.joined) button(body,"Replace invitation",() => save("reissue",{id:member.id}),"secondary");
    button(body,"Back",() => teamPage(),"secondary");
  }
  function editRole(role) {
    modal(role ? "Edit role" : "New role",'<label>Role name<input id="roleName"></label><small>Permissions from all assigned roles combine. View grants access to the entire source catalog. Select only trusted sources.</small>');
    $("#roleName").value = role?.name || "";
    const controls = [];
    const descriptions = {"organization-admin":"Full administrator · all sources, roles and members",
      "create":"Create connections and manage those you create","view":"View catalog and activity",
      "manage":"Replace credentials","manage-host":"Change host and port","manage-ca":"Approve CA certificates",
      "review":"Approve classifications and resolve drift","discover":"Test and discover","curate":"Build entity drafts",
      "publish-knowledge":"Approve and publish entities","inference":"Use this model provider",
      "query-data":"Run live read-only analytics",
      "configure-model":"Configure model and system instructions","authorize-export":"Approve AI field allowlist",
      "export-metadata":"Send approved fields to authorized providers"};
    for (const [ref,actions] of Object.entries(data.scope)) {
      const group = document.createElement("details");
      const title = document.createElement("summary");
      title.textContent = ref || "Organization";
      group.append(title);
      group.open = !!role?.grants[ref];
      for (const action of actions) controls.push([ref,action,checkOption(group,descriptions[action] || action,
        role?.grants[ref]?.includes(action))]);
      body.append(group);
    }
    button(body,"Save role",() => {
      const grants = Object.create(null);
      for (const [ref,action,box] of controls) if (box.checked) (grants[ref] ||= []).push(action);
      if (grants[""]?.includes("organization-admin") && !confirm("Everyone assigned this role will have full administrative access, including user and model management. Continue?")) return;
      return save("role",{name:$("#roleName").value,id:role?.id,grants});
    });
    button(body,"Back",() => teamPage("Roles"),"secondary");
  }
  if (section === "Members") {
    button(body,"Invite member",() => editMember());
    for (const m of data.members) {
      if (m.owner) { body.append(m.email + " · Owner"); continue; }
      const assigned = data.roles.filter(r => m.roles.includes(r.id)).map(r => r.name).join(", ");
      button(body,m.email + " · " + (!m.active ? "Disabled" : !m.joined ? "Invited" : assigned || "No roles"),
        () => editMember(m),"secondary");
    }
  } else if (section === "Roles") {
    button(body,"New role",() => editRole());
    for (const role of data.roles) button(body,role.name,() => editRole(role),"secondary");
  } else {
    if (!data.events.length) body.append("No events yet.");
    for (const e of data.events) {
      const line = document.createElement("p");
      line.textContent = [when(e.at),e.actor,e.event,e.target].join(" · ");
      body.append(line);
    }
  }
}
