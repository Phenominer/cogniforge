function certificateSettings(source, replacing=false) {
  const trust = source.trust;
  const previous = trust.fingerprint || "";
  const target = escapeText(source.ref + " · " + source.destination);
  const details = info => "<p>" + escapeText(info.subject) + "</p><small>Expires " +
    escapeText(info.expires) + "</small><pre>SHA-256\n" + escapeText(info.fingerprint) + "</pre>";
  modal("PostgreSQL trust", "<p>" + target + "</p><b>Verify hostname and certificate</b>" +
    (previous ? details(trust) : "<p>Using system CA certificates.</p>"));
  const manager = source.rights.includes("manage-ca");
  async function change(operation, extra={}) {
    const result = await request("data/ca/" + operation, {ref:source.ref, previous, ...extra});
    dialog.close();
    await refresh();
    $("#notice").textContent = result.event;
  }
  if (trust.pending && !replacing) {
    body.append("A certificate is waiting for approval. Current trust settings remain unchanged.");
    if (trust.own_upload && source.rights.includes("discover"))
      button(body,"Replace pending upload",() => certificateSettings(source,true));
    if (!manager) body.append("A user with manage-ca permission must approve the certificate.");
    if (manager) {
      const fingerprint = trust.pending;
      button(body,"Review upload",async () => {
        const info = await request("data/ca/inspect",{ref:source.ref,fingerprint});
        modal("Review uploaded CA","<p>" + target + "</p>" + details(info) +
          "<p>Verify the fingerprint independently with your database provider before approving.</p>");
        button(body,"Approve and trust",() => change("approve",{fingerprint}));
      });
      button(body,"Reject upload",() => change("reject",{fingerprint}),"secondary");
    }
    return;
  }
  if (!manager && !source.rights.includes("discover")) return;
  body.insertAdjacentHTML("beforeend", '<label>Choose CA certificate<input id="certificate" type="file" accept=".crt,.pem,.cer"></label><small>One public PEM certificate up to 16 KiB. Never select a private key.</small>');
  button(body,"Review certificate",async () => {
    const file = $("#certificate").files[0];
    if (!file || file.size > 16384) throw Error("Select one CA file up to 16 KiB.");
    const pem = await file.text();
    if (!/^\s*-----BEGIN CERTIFICATE-----\s+[a-zA-Z0-9+/=\s]+-----END CERTIFICATE-----\s*$/.test(pem))
      throw Error("Select a single public PEM certificate.");
    const info = await request("data/ca/preview", {ref:source.ref, pem});
    if (!dialog.open || !$("#certificate")) return;
    modal("Review certificate", "<p>" + target + "</p>" + details(info) +
      (manager ? "<p>Confirm the fingerprint with your provider. This replaces the trust setting for this connection only.</p>" :
        "<p>Your upload will wait for approval before it affects this connection.</p>"));
    if (replacing && info.fingerprint === trust.pending) {
      body.append("This certificate matches your pending upload. It still needs approval.");
    } else if (replacing) {
      button(body,"Replace and submit for approval",() => change("submit",
        {pem,fingerprint:info.fingerprint,replace_pending:trust.pending}));
    } else {
      button(body,manager ? "Trust for this connection" : "Upload for approval",
        () => change(manager ? "save" : "submit",{pem,fingerprint:info.fingerprint}));
    }
    button(body,"Back",() => certificateSettings(source),"secondary");
  });
  if (manager && previous && !replacing) button(body,"Restore system trust",() => {
    modal("Restore system trust?", "<p>" + target + "</p><p>Remove the custom CA and continue verifying the hostname.</p>");
    button(body,"Confirm removal",() => change("reset"));
  },"secondary");
}

