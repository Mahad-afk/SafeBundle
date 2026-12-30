import { useState, type ChangeEvent } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

type EventRow = {request:string; event:string; level:string; status_code?:number; duration_ms?:number; dependency?:string};
type Review = {policy:string; diagnostics:{service_version:string; health:string; dependencies:{name:string;status:string}[]; events:EventRow[]; capture_window?:Record<string,number>}; manifest:{event_count:number; dependency_count:number; request_alias_count:number; omitted_field_count:number; raw_request_ids_retained:boolean}};
type Preview = {review_text:string; review_sha256:string};
type Receipt = {archive_sha256:string; review_sha256:string; review_bytes:number; expected_sha256_checked:boolean};
const MAX_INPUT=1024*1024, MAX_ARCHIVE=2*MAX_INPUT+4096;
async function sha256(bytes:BufferSource):Promise<string> {
  if(!window.crypto?.subtle) throw new Error("Local browser digest checking is unavailable");
  const hash=await window.crypto.subtle.digest("SHA-256",bytes);
  return Array.from(new Uint8Array(hash),byte=>byte.toString(16).padStart(2,"0")).join("");
}
async function api(path:string, init:RequestInit={}):Promise<Response> {
  const headers=new Headers(init.headers);
  headers.set("X-SafeBundle","1");
  const res=await fetch("/api/"+path,{...init,headers,cache:"no-store",credentials:"omit",redirect:"error"});
  if(!res.ok) {
    const msg=await res.json().catch(()=>({error:"Local service unavailable"}));
    throw new Error(typeof msg.error==="string"?msg.error:"Request rejected");
  }
  return res;
}
function App(){
  const [preview,setPreview]=useState<Preview|null>(null);
  const [approved,setApproved]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [archiveSha,setArchiveSha]=useState("");
  const [receipt,setReceipt]=useState<Receipt|null>(null);
  const [expected,setExpected]=useState("");
  const [verifyFile,setVerifyFile]=useState<File|null>(null);
  const review:Review|null=preview?JSON.parse(preview.review_text):null;
  const reset=()=>{setPreview(null);setApproved(false);setArchiveSha("");setError("");};
  async function load(file?:File){
    reset();setBusy(true);
    try {
      if(file && file.size>MAX_INPUT) throw new Error("Capture exceeds 1 MiB");
      const res=file?await api("preview",{method:"POST",headers:{"Content-Type":"application/json"},body:file}):await api("demo");
      const candidate=await res.json() as Preview;
      if(typeof candidate.review_text!=="string" ||
         await sha256(new TextEncoder().encode(candidate.review_text))!==candidate.review_sha256)
        throw new Error("Review digest mismatch; approval is unavailable");
      try {JSON.parse(candidate.review_text);} catch {throw new Error("Invalid local review response");}
      setPreview(candidate);
    }catch(e){setError(e instanceof Error?e.message:"Preview failed");}
    finally{setBusy(false);}
  }
  function pick(e:ChangeEvent<HTMLInputElement>){
    const file=e.target.files?.[0];e.target.value="";
    if(file) void load(file);
  }
  async function download(){
    if(!preview||!approved||busy) return;
    setBusy(true);setError("");setArchiveSha("");
    try{
      const res=await api("export",{method:"POST",headers:{"Content-Type":"application/json","X-Review-SHA256":preview.review_sha256},body:preview.review_text});
      const sha=res.headers.get("X-Archive-SHA256");
      const blob=await res.blob();
      if(blob.size>MAX_ARCHIVE || !sha || await sha256(await blob.arrayBuffer())!==sha)
        throw new Error("Archive digest or size mismatch; download refused");
      const url=URL.createObjectURL(blob);
      const a=document.createElement("a");a.href=url;a.download="safebundle.zip";a.click();
      window.setTimeout(()=>URL.revokeObjectURL(url),1000);
      setArchiveSha(sha);
    }catch(e){setError(e instanceof Error?e.message:"Export failed");}
    finally{setApproved(false);setBusy(false);}
  }
  async function verify(){
    if(!verifyFile||busy)return;
    setBusy(true);setReceipt(null);setError("");
    const file=verifyFile;
    try{
      if(file.size>MAX_ARCHIVE)throw new Error("Archive exceeds size limit");
      const headers:Record<string,string>={"Content-Type":"application/zip"};
      if(expected.trim())headers["X-Expected-SHA256"]=expected.trim();
      const res=await api("verify",{method:"POST",headers,body:file});
      const result=await res.json() as Receipt;
      if(await sha256(await file.arrayBuffer())!==result.archive_sha256 ||
         result.expected_sha256_checked!==Boolean(expected.trim()) ||
         (expected.trim()!=="" && result.archive_sha256!==expected.trim()))
        throw new Error("Verification receipt does not match the selected archive");
      setReceipt(result);
      setVerifyFile(null);
    }catch(e){setError(e instanceof Error?e.message:"Verification failed");}
    finally{setBusy(false);}
  }
  return <main>
    <header><span className="eyebrow">LOCAL DIAGNOSTICS / SAFE BUNDLE</span><h1>Review before you share.</h1>
      <p>Inspect a structured diagnostic capture, approve the exact sanitized bytes, and download a support archive. No external transmission or account.</p></header>
    <section><h2>1. Choose a capture</h2><p>Use a synthetic incident or select a structured JSON file (maximum 1 MiB). Arbitrary logs are not supported.</p>
      <div className="actions"><button disabled={busy} onClick={()=>void load()}>Load synthetic demo</button>
      <label>Choose JSON capture<input type="file" accept=".json,application/json" disabled={busy} onChange={pick}/></label>
      <button className="secondary" disabled={busy} onClick={reset}>Clear review</button></div></section>
    <div role="status" aria-live="polite">{busy?"Processing locally…":""}</div>
    {error&&<p role="alert" className="error">{error}</p>}
    {review&&preview&&<section><h2>2. Inspect the sanitized review</h2>
      <div className="metrics">{[["Health",review.diagnostics.health],["Events",review.manifest.event_count],["Request aliases",review.manifest.request_alias_count],["Omitted fields",review.manifest.omitted_field_count]].map(([label,value])=><div className="metric" key={label}><small>{label}</small><strong>{value}</strong></div>)}</div>
      <p>Service version {review.diagnostics.service_version} · Policy {review.policy}. Omitted fields are counted at projected object boundaries, not as detected secrets.</p>
      <h3>Dependencies</h3><ul>{review.diagnostics.dependencies.map(d=><li key={d.name}>{d.name}: <strong>{d.status}</strong></li>)}</ul>
      {review.diagnostics.capture_window&&<><h3>Capture window</h3><dl>{Object.entries(review.diagnostics.capture_window).map(([k,v])=><div key={k}><dt>{k.replaceAll("_"," ")}</dt><dd>{v}</dd></div>)}</dl></>}
      <h3>Incident timeline</h3><p>Capture order only; request aliases preserve equality within this review. No causality or wall-clock timing is implied.</p>
      <div className="table-wrap"><table><thead><tr><th scope="col">Order</th><th scope="col">Request</th><th scope="col">Event</th><th scope="col">Level</th><th scope="col">HTTP</th><th scope="col">Duration</th><th scope="col">Dependency</th></tr></thead>
      <tbody>{review.diagnostics.events.map((e,i)=><tr key={i}><td>{i+1}</td><td>{e.request}</td><td>{e.event}</td><td>{e.level}</td><td>{e.status_code??"—"}</td><td>{e.duration_ms===undefined?"—":e.duration_ms+" ms"}</td><td>{e.dependency??"—"}</td></tr>)}</tbody></table></div>
      <h3>Exact review bytes (JSON)</h3><pre data-testid="review-json">{preview.review_text}</pre>
      <h3>Review SHA-256</h3><code className="digest">{preview.review_sha256}</code>
      <p className="caution">Allowed metadata can still disclose sensitive information. This is not anonymization or a guarantee of safe sharing.</p>
      <label className="approval"><input type="checkbox" disabled={busy} checked={approved} onChange={e=>setApproved(e.target.checked)}/> I inspected this exact review and approve its SHA-256 for export.</label>
      <button disabled={!approved||busy} onClick={()=>void download()}>Download approved ZIP</button>
      {archiveSha&&<p>Archive SHA-256: <code className="digest" data-testid="archive-sha">{archiveSha}</code></p>}
    </section>}
    <section><h2>3. Verify an archive</h2><p>Checks the archive without extraction. An independently trusted SHA-256 additionally checks exact archive identity, not the sender's identity.</p>
      <label>Choose ZIP archive<input type="file" accept=".zip,application/zip" disabled={busy} onChange={e=>{setReceipt(null);setVerifyFile(e.target.files?.[0]??null);e.target.value="";}}/></label>
      {verifyFile&&<p>Archive selected ({verifyFile.size} bytes).</p>}
      <label>Expected archive SHA-256 (optional)<input type="text" autoComplete="off" spellCheck={false} value={expected} disabled={busy} maxLength={64} onChange={e=>{setExpected(e.target.value);setReceipt(null);}}/></label>
      <div className="actions"><button disabled={!verifyFile||busy} onClick={()=>void verify()}>Verify archive</button>
      <button className="secondary" disabled={busy} onClick={()=>{setVerifyFile(null);setReceipt(null);setExpected("");setError("");}}>Clear verification</button></div>
      {receipt&&<div role="status"><h3>Archive verified</h3><p>{receipt.expected_sha256_checked?"Trusted digest matched.":"Internal consistency only; no trusted digest supplied."}</p><code className="digest">{receipt.archive_sha256}</code><p>Review bytes: {receipt.review_bytes}</p></div>}
    </section><footer>Local only · Clear the review and close the tab when finished. Downloads remain on your device.</footer>
  </main>;
}
createRoot(document.getElementById("root")!).render(<App/>);
