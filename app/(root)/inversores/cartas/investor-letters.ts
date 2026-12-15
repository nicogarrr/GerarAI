import { authorKey, dedupeLetters, titleYear, type LetterDoc } from "./letters";

// Explicit identities only. No substring matching (Munger is not Buffett).
const AUTHORS: Record<string, string[]> = {
  buffett: [
    "Warren E. Buffett (Berkshire Hathaway)",
    "Warren Buffett",
    "Berkshire Hathaway",
    "Buffett",
  ],
  quintana: [
    "Emérito Quintana (Numantia Patrimonio)",
    "Emerito Quintana",
    "Emérito Quintana",
    "Numantia",
    "Numantia Patrimonio Global",
  ],
  "terry-smith": ["Terry Smith", "Fundsmith"],
  ackman: ["Bill Ackman", "Pershing Square"],
  "nick-sleep": [
    "Nick Sleep",
    "Nick Sleep y Qais Zakaria",
    "Nomad Investment Partnership",
  ],
  "mark-leonard": ["Mark Leonard", "Constellation Software"],
  bezos: ["Jeff Bezos"],
  munger: ["Charlie Munger"],
  pabrai: ["Mohnish Pabrai"],
  klarman: ["Seth Klarman"],
};

export function isLetterInvestor(slug: unknown): slug is string {
  return typeof slug === "string" && Object.hasOwn(AUTHORS, slug);
}

export function investorLetters(
  slug: string,
  documents: LetterDoc[],
): LetterDoc[] {
  if (!isLetterInvestor(slug)) return [];
  const aliases = new Set(AUTHORS[slug].map(authorKey));
  // Misma deduplicación que la lista de cartas: la ficha del inversor
  // no puede contar dos veces la misma carta (auditoría 9fb0e4cc).
  return dedupeLetters(documents)
    .filter(
      (doc) =>
        doc.document_type === "fund_letter" &&
        doc.status === "ready" &&
        doc.author &&
        aliases.has(authorKey(doc.author)),
    )
    // Mismo orden que la lista de cartas: fecha efectiva (publicación o
    // año del título) descendente, no título descendente.
    .sort((a, b) => {
      const effective = (doc: LetterDoc) =>
        doc.publication_date ?? (titleYear(doc.title) ? `${titleYear(doc.title)}-12-31` : "");
      return effective(b).localeCompare(effective(a)) || a.title.localeCompare(b.title, "es");
    });
}
