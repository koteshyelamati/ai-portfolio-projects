// Split report text into paragraphs of plain text, **bold** text and [n] citations.

export type Segment = { kind: "text"; text: string } | { kind: "bold"; text: string } | { kind: "cite"; n: number };

const INLINE = /(\*\*[^*\n]+\*\*|\[\d+\])/;

export function segments(paragraph: string): Segment[] {
  const out: Segment[] = [];
  for (const part of paragraph.split(INLINE)) {
    if (!part) continue;
    const cite = /^\[(\d+)\]$/.exec(part);
    if (cite) out.push({ kind: "cite", n: Number(cite[1]) });
    else if (part.startsWith("**") && part.endsWith("**") && part.length > 4) out.push({ kind: "bold", text: part.slice(2, -2) });
    else out.push({ kind: "text", text: part });
  }
  return out;
}

export function paragraphs(text: string): string[] {
  return text
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter(Boolean);
}
