// Desktop Control Nexus — Authoritative Account Sync, License Verification & Anti-Fraud Anomalies
const PAID_EDITIONS = new Set([
  "essential",
  "pro",
  "ultra",
  "business",
  "business_platinum",
  "business_black",
]);

const jsonResp = (status: number, body: Record<string, unknown>) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });

async function sha256Hex(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") return jsonResp(405, { error: "POST required" });
  const auth = req.headers.get("authorization") || "";
  if (!auth.startsWith("Bearer ")) return jsonResp(401, { error: "authentication_required" });

  const root = Deno.env.get("SUPABASE_URL") || "";
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") || "";
  if (!root || !serviceKey) return jsonResp(503, { error: "server_misconfigured" });

  try {
    const who = await fetch(`${root}/auth/v1/user`, {
      headers: { apikey: serviceKey, authorization: auth },
      signal: AbortSignal.timeout(7000),
    });
    if (!who.ok) return jsonResp(401, { error: "authentication_required" });
    const user = await who.json();
    const rawEmail = String(user?.email || "").trim().toLowerCase();
    if (!user?.id || !rawEmail || !user?.email_confirmed_at) {
      return jsonResp(403, { error: "verified_email_required" });
    }

    const body = await req.json().catch(() => ({}));
    const installId = String(body?.install_id_hash || "unknown").slice(0, 64);
    const appVersion = String(body?.app_version || "1.5.4").slice(0, 24);
    const claimedEdition = String(body?.claimed_edition || "local_free").trim().toLowerCase().slice(0, 32);
    const clientTs = Number(body?.client_ts || 0);
    const serverTs = Math.floor(Date.now() / 1000);
    const emailHash = await sha256Hex(rawEmail);
    const provider = String(user?.app_metadata?.provider || "email").slice(0, 24);

    const sbHeaders = {
      apikey: serviceKey,
      authorization: `Bearer ${serviceKey}`,
      "content-type": "application/json",
    };

    // 1. Load or upsert verified account (zero plaintext PII)
    const accRes = await fetch(
      `${root}/rest/v1/dcn_accounts_v1?account_email_sha256=eq.${emailHash}&select=active_install_hashes`,
      { headers: sbHeaders },
    );
    const existingAcc = accRes.ok ? await accRes.json() : [];
    const prevHashes: string[] = Array.isArray(existingAcc?.[0]?.active_install_hashes)
      ? existingAcc[0].active_install_hashes
      : [];
    const nextHashes = Array.from(new Set([...prevHashes, installId])).slice(-5);
    const isDeviceBurst = prevHashes.length >= 5 && !prevHashes.includes(installId);

    await fetch(`${root}/rest/v1/dcn_accounts_v1`, {
      method: "POST",
      headers: { ...sbHeaders, Prefer: "resolution=merge-duplicates" },
      body: JSON.stringify({
        account_email_sha256: emailHash,
        provider,
        verified_oauth: true,
        last_active_at: new Date(serverTs * 1000).toISOString(),
        last_app_version: appVersion,
        active_install_hashes: nextHashes,
      }),
    });

    // 2. Query authoritative active Stripe-backed license
    const nowIso = new Date(serverTs * 1000).toISOString();
    const licRes = await fetch(
      `${root}/rest/v1/dcn_licenses_v1?account_email_sha256=eq.${emailHash}&status=eq.active&expires_at=gt.${encodeURIComponent(nowIso)}&order=expires_at.desc&limit=1`,
      { headers: sbHeaders },
    );
    const licRows = licRes.ok ? await licRes.json() : [];
    const activeLic = Array.isArray(licRows) && licRows.length > 0 ? licRows[0] : null;
    const authoritativeEdition = activeLic ? String(activeLic.edition) : "local_free";

    // 3. Anti-fraud anomaly checks
    const anomalies: Array<Record<string, unknown>> = [];
    if (PAID_EDITIONS.has(claimedEdition) && claimedEdition !== authoritativeEdition) {
      anomalies.push({
        event_type: "unlicensed_claim",
        severity: "high",
        install_id_hash: installId,
        account_email_sha256: emailHash,
        claimed_edition: claimedEdition,
        authoritative_edition: authoritativeEdition,
        app_version: appVersion,
        details: { reason: "client_claimed_paid_tier_without_active_license" },
      });
    }
    if (clientTs > 0 && Math.abs(serverTs - clientTs) > 600) {
      anomalies.push({
        event_type: "clock_rollback",
        severity: "warn",
        install_id_hash: installId,
        account_email_sha256: emailHash,
        claimed_edition: claimedEdition,
        authoritative_edition: authoritativeEdition,
        app_version: appVersion,
        details: { client_ts: clientTs, server_ts: serverTs, drift_sec: serverTs - clientTs },
      });
    }
    if (isDeviceBurst) {
      anomalies.push({
        event_type: "multi_device_burst",
        severity: "warn",
        install_id_hash: installId,
        account_email_sha256: emailHash,
        claimed_edition: claimedEdition,
        authoritative_edition: authoritativeEdition,
        app_version: appVersion,
        details: { known_devices: prevHashes.length },
      });
    }
    if (anomalies.length > 0) {
      await fetch(`${root}/rest/v1/dcn_telemetry_anomalies_v1`, {
        method: "POST",
        headers: sbHeaders,
        body: JSON.stringify(anomalies),
      });
    }

    if (!activeLic) {
      return jsonResp(200, {
        server_ts: serverTs,
        action: "downgrade_to_free",
        authoritative_edition: "local_free",
        account_email_sha256: emailHash,
        license_envelope: null,
      });
    }

    const expTs = Math.floor(new Date(activeLic.expires_at).getTime() / 1000);
    return jsonResp(200, {
      server_ts: serverTs,
      action: "unlock",
      authoritative_edition: authoritativeEdition,
      account_email_sha256: emailHash,
      offline_grace_until: Math.min(expTs, serverTs + 72 * 3600),
      license_envelope: activeLic.signed_envelope || null,
    });
  } catch {
    return jsonResp(503, { error: "sync_unavailable" });
  }
});
