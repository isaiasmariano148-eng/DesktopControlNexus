// Meeting point for the attended remote control. It only stores short encrypted notes for a few minutes:
// it never receives the code, a name, a screen or a command. Deploy with verify_jwt = false.
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const TTL_MS = 10 * 60 * 1000;
const say = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });

Deno.serve(async (req) => {
  if (req.method !== "POST") return say(405, { error: "method" });
  if (Number(req.headers.get("content-length") ?? 0) > 30000) return say(413, { error: "size" });
  let d: Record<string, unknown>;
  try {
    const raw = await req.text();
    if (raw.length > 30000) return say(413, { error: "size" });
    d = JSON.parse(raw);
  } catch {
    return say(400, { error: "json" });
  }
  const room = String(d?.room ?? ""), side = String(d?.side ?? "");
  if (!/^[0-9a-f]{32}$/.test(room) || (side !== "host" && side !== "guest")) return say(400, { error: "room" });
  const since = new Date(Date.now() - TTL_MS).toISOString();

  if (d.op === "get") {
    const after = Math.max(0, Math.floor(Number(d.after) || 0));
    const { data, error } = await db.from("dcn_meeting").select("id,blob").eq("room", room).eq("side", side)
      .gt("id", after).gt("created_at", since).order("id").limit(8);
    return error ? say(500, { error: "db" }) : say(200, { msgs: data.map((m) => ({ n: m.id, blob: m.blob })) });
  }
  if (d.op === "put") {
    const blob = String(d.blob ?? "");
    if (!/^[A-Za-z0-9+/=]{16,24000}$/.test(blob)) return say(400, { error: "blob" });
    await db.from("dcn_meeting").delete().lt("created_at", since);
    const inRoom = await db.from("dcn_meeting").select("id", { count: "exact", head: true }).eq("room", room);
    const total = await db.from("dcn_meeting").select("id", { count: "exact", head: true });
    if (inRoom.error || total.error) return say(500, { error: "db" });
    if ((inRoom.count ?? 0) >= 8 || (total.count ?? 0) >= 5000) return say(429, { error: "busy" });
    const { error } = await db.from("dcn_meeting").insert({ room, side, blob });
    return error ? say(500, { error: "db" }) : say(200, { ok: true });
  }
  return say(400, { error: "op" });
});
