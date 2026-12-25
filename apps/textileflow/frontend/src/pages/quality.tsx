import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useState } from "react";
import { useUser } from "@/components/shell";
import { Confirm, Empty, Field, Heading, Load, Pager, Problem, Sheet, Tag } from "@/components/ui";
import { api, type ApiError, dateTime, number, type Paged, queryClient, useApi, words } from "@/lib/api";

const V = "/vqc/api/v1";
export const DECISION_TONE: Record<string, "good" | "warn" | "bad"> = { ACCEPT: "good", MANUAL_REVIEW: "warn", REJECT: "bad", UNUSABLE: "bad" };
export const DECISION_TEXT: Record<string, string> = { ACCEPT: "Accept", MANUAL_REVIEW: "Needs a person", REJECT: "Reject proposed", UNUSABLE: "Unusable image" };
export const DISPOSITION_TEXT: Record<string, string> = { ACCEPT: "Accepted", REJECT: "Rejected", REPAIR_RECOMMENDED: "Repair recommended", RECAPTURE: "Capture again", REINSPECT: "Inspect again" };
const DISPOSITION_TONE: Record<string, "good" | "warn" | "bad"> = { ACCEPT: "good", REINSPECT: "warn", RECAPTURE: "warn", REJECT: "bad", REPAIR_RECOMMENDED: "bad" };
const HEALTH: Record<string, [string, "good" | "warn" | "bad"]> = { ONLINE: ["Online", "good"], OFFLINE: ["Offline", "bad"], NEVER_SEEN: ["Never seen", "warn"] };
const RECOMMENDED: Record<string, string> = { MANUAL_REVIEW: "asked for a person's review", REJECT: "proposed rejection", ACCEPT: "accepted it" };
const pct = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${number(v * 100, 1)}%`);

function Decision({ d }: { d: { status: string; decision: string | null } }) {
  const key = d.status === "UNUSABLE" ? "UNUSABLE" : d.decision!;
  return <Tag value={DECISION_TEXT[key]} tone={DECISION_TONE[key]} />;
}

/** Inspections by VisionQC, a separate service. Every image in this demo is synthetic or replayed. */
export function Quality() {
  const user = useUser();
  const navigate = useNavigate();
  const params = useSearchParams()[0];
  const view = new URLSearchParams(params);
  if (!view.has("review")) view.set("review", "PENDING");
  const set = (k: string, v: string) => { const next = new URLSearchParams(view); next.set(k, v); next.delete("page"); navigate(`/quality?${next}`, { replace: true }); };
  const summary = useApi<any>(`${V}/summary`);
  const list = useApi<Paged<any>>(`${V}/inspections?${view}`);
  return (
    <>
      <Heading title="Fabric inspection" note="VisionQC scores each image with a fitted anomaly model. The model only recommends: a person decides every rejection. Images here are synthetic or replayed, not from a camera.">
        <Link className="btn" to="/quality/model">Model and evaluation</Link>
      </Heading>
      <Load from={summary}>{(s) => (
        <dl className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {[["Inspections", number(s.inspections)], ["Waiting for a person", number(s.awaiting_review)], ["Accepted by the model", number(s.by_decision.ACCEPT ?? 0)],
            ["Rejections confirmed / overturned", `${number(s.rejections_confirmed)} / ${number(s.rejections_overturned)}`], ["Unusable images", number(s.by_decision.UNUSABLE ?? 0)],
            ["Time per image, p50 / p95", s.latency_ms_p50 === null ? "–" : `${number(s.latency_ms_p50)} / ${number(s.latency_ms_p95)} ms`]].map(([k, v]) => (
            <div key={k} className="sheet px-3 py-2"><dt className="text-xs text-muted">{k}</dt><dd className="font-semibold tabular-nums">{v}</dd></div>))}
        </dl>
      )}</Load>
      {user.quality.includes("quality.inspect") && <Upload done={(id) => navigate(`/quality/${id}`)} />}
      <Stations />
      <div className="mb-3 flex flex-wrap gap-2">
        <select aria-label="Review" className="input w-auto" value={view.get("review") ?? ""} onChange={(e) => set("review", e.target.value)}>
          <option value="PENDING">Waiting for a person</option><option value="DONE">Decided</option><option value="">All</option></select>
        <select aria-label="Model recommendation" className="input w-auto" value={view.get("decision") ?? ""} onChange={(e) => set("decision", e.target.value)}>
          <option value="">Any recommendation</option>{Object.entries(DECISION_TEXT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      </div>
      <Load from={list}>{(d) => (
        <Sheet>
          {d.items.length ? <table className="grid-table">
            <thead><tr><th>Inspection</th><th>Source</th><th>Batch</th><th>Order</th><th>File</th><th className="num">Score</th><th>Model</th><th>Final</th><th>When</th></tr></thead>
            <tbody>{d.items.map((r) => <tr key={r.id}>
              <td><Link className="link" to={`/quality/${r.id}`}>{r.id}</Link>{r.reinspection_of && <span className="text-xs text-muted"> again, of {r.reinspection_of}</span>}</td><td>{words(r.source)}</td><td>{r.batch_ref ?? ""}</td><td>{r.order_ref ?? ""}</td>
              <td className="max-w-48 truncate" title={r.filename ?? undefined}>{r.filename}</td><td className="num">{r.score === null ? "" : number(r.score, 3)}</td>
              <td><Decision d={r} /></td><td>{r.disposition ? DISPOSITION_TEXT[r.disposition] : <span className="text-muted">Open</span>}</td><td className="whitespace-nowrap">{dateTime(r.created_at)}</td></tr>)}</tbody>
          </table> : <Empty>No inspection matches.</Empty>}
          <Pager {...d} go={(p) => set("page", String(p))} />
        </Sheet>
      )}</Load>
    </>
  );
}

function Stations() {
  const stations = useApi<any[]>(`${V}/stations`);
  return (
    <Load from={stations}>{(s) => (
      <Sheet title="Stations and image sources" note="A camera or replay client reports in while it runs. Offline means nothing has been heard for two minutes; uploads from this page have no health.">
        <table className="grid-table">
          <thead><tr><th>Station</th><th>Source</th><th>Health</th><th>Last heard</th></tr></thead>
          <tbody>{s.flatMap((st) => st.devices.filter((d: any) => d.health).map((d: any) => <tr key={d.code}>
            <td>{st.name}</td><td>{d.label}</td><td><Tag value={HEALTH[d.health][0]} tone={HEALTH[d.health][1]} /></td>
            <td className="whitespace-nowrap">{d.last_seen_at ? dateTime(d.last_seen_at) : <span className="text-muted">Never</span>}</td></tr>))}</tbody>
        </table>
      </Sheet>
    )}</Load>
  );
}

function Upload({ done, again }: { done: (id: number) => void; again?: { id: number; station: string; batch: string | null } }) {
  const stations = useApi<any[]>(`${V}/stations`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true); setError(undefined);
    try { done((await api<any>(`${V}/inspections`, new FormData(e.currentTarget))).id); } catch (err) { setError(err as ApiError); }
    setBusy(false);
  }
  return (
    <Sheet title={again ? "Inspect the item again" : "Inspect an image"} note={again ? `A new image of the same item, for example after repair. It is linked to inspection ${again.id}, which stays as it was${again.batch ? `; batch ${again.batch} is carried over` : ""}.` : "PNG or JPEG of fabric, up to 10 MB. The demo images are in datasets/synthetic/fabric/images."}>
      <form className="flex flex-wrap items-end gap-3 p-3.5" onSubmit={submit}>
        {again && <input type="hidden" name="reinspection_of" value={again.id} />}
        <label className="grid gap-1"><span>Image</span><input name="image" type="file" accept="image/png,image/jpeg" required className="input" /></label>
        <label className="grid gap-1"><span>Station</span><Load from={stations}>{(s) => <select name="station" className="input w-auto" defaultValue={again?.station}>{s.map((x) => <option key={x.code} value={x.code}>{x.name}</option>)}</select>}</Load></label>
        {!again && <label className="grid gap-1"><span>Batch or roll</span><input name="batch_ref" className="input w-40" maxLength={60} /></label>}
        {!again && <label className="grid gap-1"><span>Order</span><input name="order_ref" className="input w-40" maxLength={60} /></label>}
        <button className="btn btn-main" disabled={busy || !stations.data?.length}>{busy ? "Inspecting…" : again ? "Inspect again" : "Inspect"}</button>
      </form>
      {error && <div className="px-3.5 pb-3.5"><Problem error={error} /></div>}
    </Sheet>
  );
}

export function Inspection() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const insp = useApi<any>(`${V}/inspections/${id}`);
  const [overlay, setOverlay] = useState(true);
  return (
    <Load from={insp}>{(d) => (
      <>
        <Heading title={`Inspection ${d.id}`} note={<>{words(d.source)} at {d.station_name}{d.batch_ref && <>, batch {d.batch_ref}</>}{d.order_ref && <>, order {d.order_ref}</>}. By {d.created_by}, {dateTime(d.created_at)}. Model <code>{d.model_version}</code>.{d.reinspection_of && <> Inspects again the item of <Link className="link" to={`/quality/${d.reinspection_of}`}>inspection {d.reinspection_of}</Link>.</>}</>}>
          <Link className="btn" to="/quality">All inspections</Link>
        </Heading>
        <div className="grid gap-4 lg:grid-cols-[minmax(0,32rem)_1fr]">
          <Sheet title="Image" action={d.has_heatmap && <label className="text-muted"><input type="checkbox" checked={overlay} onChange={(e) => setOverlay(e.target.checked)} /> Show where the model looked unusual</label>}>
            <div className="p-3.5">
              <div className="relative">
                <img src={`${V}/inspections/${d.id}/image`} alt={`Inspected image ${d.filename ?? d.id}`} className="block w-full [image-rendering:pixelated]" />
                {d.has_heatmap && overlay && <img src={`${V}/inspections/${d.id}/heatmap`} alt="" className="absolute inset-0 h-full w-full" />}
              </div>
              <p className="mt-2 text-xs text-muted">{d.width} × {d.height} pixels. SHA-256 {d.image_sha256.slice(0, 16)}…</p>
            </div>
          </Sheet>
          <div className="min-w-0">
            <Sheet title="Model recommendation">
              <div className="space-y-2 p-3.5">
                <p><Decision d={d} /> {d.status === "UNUSABLE" ? "The image was not scored:" : <>Anomaly score <strong className="tabular-nums">{number(d.score, 3)}</strong>.</>}</p>
                {d.problems.length > 0 && <ul className="list-disc pl-5">{d.problems.map((p: string) => <li key={p}>{p}</li>)}</ul>}
                {d.status === "SCORED" && <ScoreBar score={d.score} policy={d.policy} />}
                <p className="text-xs text-muted">The score says how unlike the good training images this one is. It is not a defect type. Thresholds were set on validation images: below {number(d.policy.review_from, 3)} accept; from there a person looks; from {number(d.policy.reject_from, 3)} rejection is proposed. Inspected in {number(d.latency_ms)} ms.</p>
              </div>
            </Sheet>
            <Sheet title="Decision">
              <div className="p-3.5">
                {d.review ? <p><Tag value={DISPOSITION_TEXT[d.review.disposition]} tone={DISPOSITION_TONE[d.review.disposition]} /> by {d.review.reviewer}, {dateTime(d.review.reviewed_at)}: {d.review.comment}. {d.review.model_decision ? <>The model had {RECOMMENDED[d.review.model_decision]}.</> : <>The image could not be scored.</>}</p>
                  : d.disposition ? <p><Tag value="Accepted" tone="good" /> by the model, below the review threshold. No person was asked.</p>
                  : d.can_review ? <Review d={d} done={insp.reload} />
                  : <p className="text-muted">{d.blocked_reason ?? "Waiting for a decision"}.</p>}
              </div>
            </Sheet>
            {d.reinspections.length > 0 && <Sheet title="Inspected again">
              <table className="grid-table"><thead><tr><th>Inspection</th><th>Model</th><th>Final</th><th>When</th></tr></thead>
                <tbody>{d.reinspections.map((r: any) => <tr key={r.id}><td><Link className="link" to={`/quality/${r.id}`}>{r.id}</Link></td>
                  <td>{r.decision ? DECISION_TEXT[r.decision] : DECISION_TEXT.UNUSABLE}</td><td>{r.disposition ? DISPOSITION_TEXT[r.disposition] : <span className="text-muted">Open</span>}</td>
                  <td className="whitespace-nowrap">{dateTime(r.created_at)}</td></tr>)}</tbody></table>
            </Sheet>}
            {d.can_reinspect && <Upload key={d.id} done={(n) => navigate(`/quality/${n}`)} again={{ id: d.id, station: d.station, batch: d.batch_ref }} />}
          </div>
        </div>
      </>
    )}</Load>
  );
}

function ScoreBar({ score, policy }: { score: number; policy: { review_from: number; reject_from: number } }) {
  const top = Math.max(policy.reject_from * 1.3, score * 1.05);
  const at = (v: number) => `${Math.min(100, (v / top) * 100)}%`;
  return (
    <div aria-hidden className="relative mt-1 h-3 rounded bg-good-wash">
      <div className="absolute inset-y-0 bg-warn-wash" style={{ left: at(policy.review_from), width: `calc(${at(policy.reject_from)} - ${at(policy.review_from)})` }} />
      <div className="absolute inset-y-0 right-0 rounded-r bg-bad-wash" style={{ left: at(policy.reject_from) }} />
      <div className="absolute -top-1 h-5 w-0.5 bg-ink" style={{ left: at(score) }} />
    </div>
  );
}

function Review({ d, done }: { d: any; done: () => void }) {
  const unusable = d.status === "UNUSABLE";
  const options: [string, string][] = unusable ? [["RECAPTURE", "Capture the image again"]]
    : [["ACCEPT", "Accept: no defect"], ["REJECT", "Reject"], ["REPAIR_RECOMMENDED", "Recommend repair"], ["REINSPECT", "Inspect again first"]];
  const own = !!d.blocked_reason;
  const [disposition, setDisposition] = useState(options[0][0]);
  const [comment, setComment] = useState("");
  const [error, setError] = useState<ApiError>();
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try { await api(`${V}/inspections/${d.id}/review`, { disposition, comment }); done(); } catch (err) { setError(err as ApiError); }
  }
  return (
    <form onSubmit={submit}>
      <fieldset className="mb-3"><legend className="mb-1 font-medium">What happens to this item</legend>
        {options.map(([k, label]) => (
          <label key={k} className="mr-4 inline-block"><input type="radio" name="disposition" value={k} checked={disposition === k} disabled={k === "REJECT" && own} onChange={() => setDisposition(k)} /> {label}</label>))}
        {own && !unusable && <p className="text-xs text-muted">{d.blocked_reason}.</p>}
      </fieldset>
      <Field label="Reason" hint="Recorded with your name beside the model's recommendation. Rejecting here does not move stock. Inspect again first keeps any hold and asks for a new image.">
        {(p) => <textarea {...p} className="input" rows={2} required minLength={5} value={comment} onChange={(e) => setComment(e.target.value)} />}
      </Field>
      {error && <div className="mt-2"><Problem error={error} /></div>}
      <div className="mt-3 flex justify-end"><button className="btn btn-main">Record decision</button></div>
    </form>
  );
}

function Versions() {
  const user = useUser();
  const list = useApi<any>(`${V}/models`);
  const [pick, setPick] = useState<any>();
  const admin = user.quality.includes("quality.model");
  return (
    <Load from={list}>{(l) => (
      <Sheet title="Fitted versions" note={admin ? "Switching changes which version scores new images. Inspections already made keep the version that scored them. The switch is recorded with your reason." : "Only an administrator can switch the version in use."}>
        <table className="grid-table">
          <thead><tr><th>Version</th><th>Fitted</th><th className="num">Training images</th><th className="num">Review from</th><th className="num">Reject from</th><th className="num">Inspections scored</th><th></th></tr></thead>
          <tbody>{l.versions.map((v: any) => <tr key={v.version}>
            <td><code>{v.version}</code>{v.current && <> <Tag value="In use" tone="good" /></>}</td><td className="whitespace-nowrap">{v.fitted_at ? dateTime(v.fitted_at) : "–"}</td>
            <td className="num">{v.train_images ?? "–"}</td><td className="num">{v.policy ? number(v.policy.review_from, 3) : "–"}</td><td className="num">{v.policy ? number(v.policy.reject_from, 3) : "–"}</td>
            <td className="num">{number(v.inspections)}</td>
            <td>{admin && !v.current && <button className="btn" onClick={() => setPick(v)}>Use this version</button>}</td></tr>)}</tbody>
        </table>
        {pick && <Confirm title={`Score new images with ${pick.version}?`} label="Switch version" reason="required"
          body={<>The version is loaded and checked first; if it cannot be loaded nothing changes. {l.current && <>You can switch back to <code>{l.current}</code> the same way.</>}</>}
          onClose={() => setPick(undefined)} run={async (reason) => { await api(`${V}/models/current`, { version: pick.version, reason }); await queryClient.invalidateQueries(); }} />}
      </Sheet>
    )}</Load>
  );
}

export function QualityModel() {
  const m = useApi<any>(`${V}/model`);
  return (
    <Load from={m}>{(m) => (
      <>
        <Heading title="Inspection model" note="What scores the images, what it was fitted on, and how it did on images it had not seen.">
          <Link className="btn" to="/quality">Inspections</Link>
        </Heading>
        <Sheet title={m.version}>
          <dl className="grid gap-x-6 gap-y-2 p-3.5 sm:grid-cols-[12rem_1fr]">
            <dt className="text-muted">Method</dt><dd>{m.algorithm}</dd>
            <dt className="text-muted">Backbone</dt><dd>{m.backbone.name}, {m.backbone.license}, not retrained</dd>
            <dt className="text-muted">Fitted on</dt><dd>{m.dataset.train_images} good images, <strong>all synthetic</strong> (generator {m.dataset.generator} v{m.dataset.generator_version}, seed {m.dataset.seed}); {number(m.fit.bank)} reference patches kept of {number(m.fit.patches)}. Fitted {dateTime(m.fitted_at)} in {m.fit.fit_seconds} s.</dd>
            <dt className="text-muted">Thresholds</dt><dd>Review from {number(m.policy.review_from, 3)}, propose rejection from {number(m.policy.reject_from, 3)}, set on {m.dataset.validation_images} validation images to catch {pct(m.policy.target_recall)} of their defects.</dd>
            <dt className="text-muted">Image check</dt><dd>Sharpness at least {number(m.quality.min_sharpness, 4)}, brightness {m.quality.min_brightness} to {m.quality.max_brightness}, contrast at least {m.quality.min_contrast}.</dd>
          </dl>
        </Sheet>
        <Versions />
        {m.evaluation ? <Sheet title="Evaluation on synthetic test images" note={`From scripts/evaluation/evaluate_vision.py, run ${dateTime(m.evaluation.run_at)}. Not a measure of real fabric or factory acceptance.`}>
          <table className="grid-table"><tbody>
            {[["Image AUROC (baseline)", `${number(m.evaluation.auroc, 3)} (${number(m.evaluation.baseline_auroc, 3)})`], ["Pixel AUROC", number(m.evaluation.pixel_auroc, 3)],
              ["Defects caught", pct(m.evaluation.recall)], ["Defects passed as good", pct(m.evaluation.false_accept_rate)], ["Good images proposed for rejection", pct(m.evaluation.false_reject_rate)],
              ["Good images sent to a person", pct(m.evaluation.good_sent_to_review)], ["Unseen texture AUROC", number(m.evaluation.unseen_auroc, 3)],
              ["Time per image, p50 / p95", `${m.evaluation.latency.single_image_ms_p50} / ${m.evaluation.latency.single_image_ms_p95} ms on CPU`]].map(([k, v]) => <tr key={k}><th className="w-72 font-normal text-muted">{k}</th><td>{v}</td></tr>)}
          </tbody></table>
          <p className="p-3.5 text-muted">One set of thresholds covers both fabrics; good jersey is almost always sent to a person. See evaluations/visionqc/vision.md.</p>
        </Sheet> : <Sheet><Empty>No evaluation of this model version yet. Run <code>make evaluate</code>.</Empty></Sheet>}
      </>
    )}</Load>
  );
}
