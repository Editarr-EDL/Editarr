import { Fragment, useId, useMemo, useState } from "react";
import type { SharingFinding, SharingPreview } from "../api/api-community-sharing";
import { CommunityIcon } from "./community-icon";
import { categoryLabel, estimateText } from "./community-master-format";

type Counts = { total: number; scanned: number | null; added: number | null; edited: number | null };
type Subcategory = { name: string; counts: Counts };
type Category = { name: string; counts: Counts; subcategories: Map<string | null, Subcategory> };
const countKeys = ["total", "scanned", "added", "edited"] as const;
const totalOnly = ["total"] as const;
type CountColumn = typeof countKeys[number];
const labels = { total: "Total", scanned: "Scanned", added: "Manually added", edited: "Manually edited" };
const emptyCounts = (): Counts => ({ total: 0, scanned: 0, added: 0, edited: 0 });
const add = (count: number | null, value: boolean | null) =>
  count === null || value === null ? null : count + Number(value);

function countFinding(counts: Counts, added: boolean | null, edited: boolean | null) {
  counts.total++;
  counts.scanned = add(counts.scanned, added === null ? null : !added);
  counts.added = add(counts.added, added);
  counts.edited = add(counts.edited, edited);
}

type SummaryFinding = Pick<SharingFinding, "category" | "subcategory"> & Partial<Pick<SharingFinding, "manual" | "note" | "channel">>;

function summarize(findings: SummaryFinding[], scan: boolean) {
  const categories = new Map<string | null, Category>();
  const totals = emptyCounts();
  const notes = new Set<string>();
  let hasAudio = false;
  for (const finding of findings) {
    const { category, subcategory, manual, note } = finding;
    // A raw scan has no manual changes, including previews from before tracking was introduced.
    const added = scan ? false : manual?.added ?? null;
    const edited = scan ? false : manual?.edited ?? null;
    const group = categories.get(category) ?? {
      name: category ? categoryLabel(category) : "Unclassified", counts: emptyCounts(), subcategories: new Map(),
    };
    categories.set(category, group);
    const sub = group.subcategories.get(subcategory) ?? {
      name: subcategory && subcategory !== category ? categoryLabel(subcategory) : "General", counts: emptyCounts(),
    };
    group.subcategories.set(subcategory, sub);
    for (const counts of [totals, group.counts, sub.counts]) countFinding(counts, added, edited);
    if (finding.channel === "audio" || finding.channel === "both") hasAudio = true;
    if (note) notes.add(note);
  }
  return { totals, categories, notes: [...notes], hasAudio };
}

function Count({ value }: { value: number | null }) {
  return value === null ? <><span aria-hidden="true">—</span><span className="visually-hidden">Unknown</span></> : value;
}

function CountCells({ counts, columns }: { counts: Counts; columns: readonly CountColumn[] }) {
  return <>{columns.map((key) => <td key={key}><Count value={counts[key]} /></td>)}</>;
}

function CategoryCounts({ categories, columns }: { categories: Map<string | null, Category>; columns: readonly CountColumn[] }) {
  const id = useId();
  const [expanded, setExpanded] = useState<ReadonlySet<string | null>>(() => new Set());
  return <table className="sharing-category-table" aria-label="Filter counts by category">
    <colgroup><col />{columns.map((key) => <col key={key} />)}</colgroup>
    <thead><tr><th scope="col">Category</th>{columns.map((key) =>
      <th scope="col" key={key} aria-label={labels[key]}>{key === "added" ? "Added" : key === "edited" ? "Edited" : labels[key]}</th>)}
    </tr></thead>
    {[...categories].sort(([, a], [, b]) => b.counts.total - a.counts.total || a.name.localeCompare(b.name))
      .map(([key, { name, counts, subcategories }], index) => {
        const open = expanded.has(key);
        const region = id + "-" + index;
        return <Fragment key={key === null ? "unclassified" : "category-" + key}>
          <tbody><tr className="sharing-category">
            <th scope="row"><button type="button" aria-expanded={open} aria-controls={region}
              onClick={() => setExpanded((previous) => {
                const next = new Set(previous);
                if (next.has(key)) next.delete(key);
                else next.add(key);
                return next;
              })}><CommunityIcon name="expand" />{name}</button></th><CountCells counts={counts} columns={columns} />
          </tr></tbody>
          <tbody id={region} hidden={!open}>
            {[...subcategories].sort(([, a], [, b]) => a.name.localeCompare(b.name)).map(([key, sub]) =>
              <tr className="sharing-subcategory" key={key ?? "unclassified"}><th scope="row">
                <span className="visually-hidden">{name}, </span>{sub.name}</th><CountCells counts={sub.counts} columns={columns} /></tr>)}
          </tbody>
        </Fragment>;
      })}
  </table>;
}

export function SharingPreviewDetails({ value }: { value: SharingPreview }) {
  const { artifact, exclusions, warnings } = value.preview;
  const submission = artifact.schemaVersion === "community-artifact-3";
  const columns = submission ? totalOnly : countKeys;
  const { totals, categories, hasAudio, notes } = useMemo(
    () => artifact.schemaVersion === "community-artifact-3"
      ? summarize(artifact.entries.filter((entry) => entry.kind === "support"), false)
      : summarize(artifact.findings, artifact.kind === "scan"), [artifact]);
  const issueCounts = new Map<string, number>();
  for (const { reason, channel } of exclusions ?? []) {
    const label = reason === "other_audio_track" ? "Audio from another track" :
      [channel ? categoryLabel(channel) : "", categoryLabel(reason)].filter(Boolean).join(" · ");
    issueCounts.set(label, (issueCounts.get(label) ?? 0) + 1);
  }
  const unknownAudio = !submission && artifact.audio_association === "unknown";
  const notices = warnings.filter((warning) => warning !== "audio_track_unknown" || !unknownAudio);
  const hasUnknownCounts = columns.some((key) => totals[key] === null);
  const work = submission ? artifact.work : value.work;
  return <section className="sharing-preview" aria-label="Filter summary">
    <h3>Filter summary</h3>
    {value.estimates && <div className="sharing-master-estimates">
      {work && <p className="sharing-name">{work.title}{work.year ? ` (${work.year})` : ""}
        {value.versionChoice && ` · ${value.versionChoice.label}`}</p>}
      <p role="status"><strong>{estimateText({ estimates: value.estimates })}</strong></p>
      <p className="muted-copy">Counts are estimates. The community service makes the final match.</p>
    </div>}
    <dl className="sharing-totals">{columns.map((key) => <div key={key}>
      <dt>{labels[key]}</dt><dd><Count value={totals[key]} /></dd>
    </div>)}</dl>
    {categories.size ? <CategoryCounts categories={categories} columns={columns} /> : <p>No filters to share.</p>}
    {!submission && (totals.edited !== 0 || hasUnknownCounts) && categories.size > 0 && <p className="muted-copy">
      {[totals.edited !== 0 && "Edited filters can also count as scanned or added.",
        hasUnknownCounts && "A dash indicates an unknown count."].filter(Boolean).join(" ")}
    </p>}
    {unknownAudio && <p role="status">Audio track unknown. Review required.</p>}
    {notices.length > 0 && <ul aria-label="Sharing warnings">{notices.map((notice) => <li key={notice}>
      {notice === "audio_fingerprint_unsupported"
        ? "Audio fingerprint unavailable for this track. Recipients must verify the audio track and timing."
        : categoryLabel(notice)}
    </li>)}</ul>}
    {issueCounts.size > 0 && <ul aria-label="Excluded filters">{[...issueCounts].map(([label, count]) =>
      <li key={label}>{label} excluded from {count} {count === 1 ? "filter" : "filters"}</li>)}</ul>}
    {hasAudio && <p className="muted-copy">Shared audio filters include time ranges, classifications, and any public notes. View detected words in the local scan.</p>}
    {submission && artifact.entries.some((entry) => entry.kind === "support" && entry.expression) &&
      <p className="muted-copy">Shared language filters include flagged words or phrases.</p>}
    {notes.length > 0 && <details className="sharing-public-notes">
      <summary tabIndex={0}>Public notes ({notes.length})</summary>
      <ul>{notes.map((note) => <li key={note}>{note}</li>)}</ul>
    </details>}
  </section>;
}
