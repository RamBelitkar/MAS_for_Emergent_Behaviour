// First start of the installed app on a lab PC (README_INSTALLATION §4-5). A town PC imports its
// setup file; the monitoring PC creates the lab and gets one setup file per PC.
import { useEffect, useState } from "react";
import type { LabTownId } from "../../../../preload/api";

const TOWNS: LabTownId[] = ["town-a", "town-b", "town-c"];
const HOST = /^[A-Za-z0-9.-]+(?::\d{1,5})?$/;

export function Setup() {
  const [info, setInfo] = useState<{ home: string; addresses: string[] } | null>(null);
  const [step, setStep] = useState<"choose" | "create" | "done">("choose");
  const [msg, setMsg] = useState<{ tone: "critical" | "good"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [hosts, setHosts] = useState<Record<LabTownId, string>>({ "town-a": "", "town-b": "", "town-c": "" });
  const [me, setMe] = useState("");
  const [files, setFiles] = useState<string[]>([]);

  useEffect(() => {
    void window.mas.lab.info().then((i) => { setInfo(i); setMe(i.addresses[0] ?? ""); });
  }, []);

  async function importFile() {
    setBusy(true); setMsg(null);
    try {
      const r = await window.mas.lab.importSetup();
      if (r.ok) { setMsg({ tone: "good", text: "Setup file installed. Starting…" }); await window.mas.lab.relaunch(); }
      else if (r.message) setMsg({ tone: "critical", text: r.message });
    } finally { setBusy(false); }
  }

  const towns = TOWNS.filter((t) => hosts[t].trim() !== "").map((id) => ({ id, host: hosts[id].trim() }));
  const bad = [...towns.map((t) => t.host), me.trim()].filter((h) => !HOST.test(h));
  const dup = new Set(towns.map((t) => t.host)).size !== towns.length || towns.some((t) => t.host === me.trim());
  const canCreate = towns.length > 0 && me.trim() !== "" && bad.length === 0 && !dup;

  async function create() {
    setBusy(true); setMsg(null);
    try {
      const r = await window.mas.lab.create({ towns, observer: me.trim() });
      if (r.ok) { setFiles(r.files); setStep("done"); }
      else setMsg({ tone: "critical", text: r.message });
    } catch (e) { setMsg({ tone: "critical", text: (e as Error).message }); } finally { setBusy(false); }
  }

  return (
    <div className="setup">
      <div className="setup-card">
        <h1>Set up this PC</h1>
        {step === "choose" && (
          <>
            <p className="muted">Every lab PC runs this same app. Choose what this PC is.</p>
            <div className="setup-choices">
              <section>
                <h2>A town PC</h2>
                <p>Import the setup file made for this PC on the monitoring PC (for example <code>town-b.maslab</code>).</p>
                <button className="primary" disabled={busy} onClick={importFile}>Import setup file…</button>
              </section>
              <section>
                <h2>The monitoring PC</h2>
                <p>Type the towns' addresses once. This makes one setup file for every PC.</p>
                <button disabled={busy} onClick={() => setStep("create")}>Create the lab…</button>
                <p className="muted small">Already created? Import <code>observer.maslab</code> with the button on the left.</p>
              </section>
            </div>
          </>
        )}
        {step === "create" && (
          <>
            <p className="muted">The LAN address (IPv4) of each town PC. Leave a row empty for fewer towns. Find a PC's address with <code>ipconfig</code> (Windows) or <code>ip -4 addr</code> (Linux).</p>
            <table className="setup-form">
              <tbody>
                {TOWNS.map((t) => (
                  <tr key={t}>
                    <th>{t}</th>
                    <td><input value={hosts[t]} placeholder="192.168.1.11" aria-label={`${t} address`} onChange={(e) => setHosts({ ...hosts, [t]: e.target.value })} /></td>
                  </tr>
                ))}
                <tr>
                  <th>this PC (monitoring)</th>
                  <td>
                    <input value={me} aria-label="this PC's address" onChange={(e) => setMe(e.target.value)} />
                    {info && info.addresses.length > 1 && <span className="muted small"> this PC: {info.addresses.join(", ")}</span>}
                  </td>
                </tr>
              </tbody>
            </table>
            {bad.length > 0 && <p className="setup-msg critical">Not an address: {bad.join(", ")}</p>}
            {dup && <p className="setup-msg critical">Every PC needs its own address.</p>}
            <div className="setup-actions">
              <button disabled={busy} onClick={() => setStep("choose")}>Back</button>
              <button className="primary" disabled={busy || !canCreate} onClick={create}>Create setup files</button>
            </div>
          </>
        )}
        {step === "done" && (
          <>
            <p>Setup files made. Copy each one to its PC on a USB stick:</p>
            <ul className="setup-files">{files.map((f) => <li key={f}><code>{f}</code></li>)}</ul>
            <p className="muted">They hold private keys: do not send them by e-mail or chat, and delete them from the USB stick after importing. On each town PC: install the app, open it, <b>Import setup file…</b></p>
            <div className="setup-actions">
              <button onClick={() => void window.mas.lab.openSetupFolder()}>Open the folder</button>
              <button className="primary" onClick={() => void window.mas.lab.relaunch()}>Start the monitoring station</button>
            </div>
          </>
        )}
        {msg && <pre className={`setup-msg ${msg.tone}`}>{msg.text}</pre>}
        {info && <p className="muted small">Data folder: <code>{info.home}</code></p>}
      </div>
    </div>
  );
}
