import type { ResearchResult } from "../api/types";
import { paragraphs, segments } from "../lib/citations";

export function Report({ result }: { result: ResearchResult }) {
  const known = new Set(result.sources.map((s) => s.n));
  const failures = result.search_failures ?? [];
  return (
    <article className="card report" aria-labelledby="report-title">
      <h2 id="report-title">Report</h2>
      <p className="meta">
        {result.approved ? "Approved by the reviewer" : "Not approved by the reviewer"} ·{" "}
        {result.revisions === 1 ? "1 draft" : `${result.revisions} drafts`}
      </p>
      {!result.approved && result.reviewer_feedback && <p className="feedback">Reviewer: {result.reviewer_feedback}</p>}
      {failures.length > 0 && (
        <div className="feedback" role="status">
          <p>
            {failures.length === 1 ? "1 search" : `${failures.length} searches`} failed, so this answer may be
            missing sources:
          </p>
          <ul>
            {failures.map((f, i) => (
              <li key={i}>
                {f.query} — {f.error}
              </li>
            ))}
          </ul>
        </div>
      )}
      {paragraphs(result.answer).map((p, i) => (
        <p key={i}>
          {segments(p).map((s, j) => {
            if (s.kind === "bold") return <strong key={j}>{s.text}</strong>;
            if (s.kind === "text") return <span key={j}>{s.text}</span>;
            if (!known.has(s.n)) return <span key={j} className="cite missing">[{s.n}]</span>;
            return (
              <a key={j} className="cite" href={`#source-${s.n}`} aria-label={`Source ${s.n}`}>
                [{s.n}]
              </a>
            );
          })}
        </p>
      ))}
      <h3>Sources</h3>
      {result.sources.length === 0 ? (
        <p className="muted">No sources were found.</p>
      ) : (
        <ol className="sources">
          {result.sources.map((s) => (
            <li key={s.n} id={`source-${s.n}`} value={s.n} className={s.cited ? undefined : "uncited"}>
              <a href={s.url} target="_blank" rel="noreferrer noopener">
                {s.title || s.url}
              </a>
              <span className="url">{s.url}</span>
              {!s.cited && <span className="badge">not cited</span>}
            </li>
          ))}
        </ol>
      )}
    </article>
  );
}
