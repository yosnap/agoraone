import type { InvoiceFields, VatLine } from '../api/core';

/** An amount typed the Spanish way («1.234,50», «12,5 €») or with a point; null when it is empty or not a number. */
export function parseAmount(text: string | null | undefined): number | null {
  if (text === null || text === undefined) return null;
  let clean = text.replace(/[^\d,.-]/g, '');
  if (!clean) return null;
  if (/^-?\d{1,3}(\.\d{3})+$/.test(clean)) clean = clean.replace(/\./g, '');
  else if (clean.includes(',') && clean.includes('.')) clean = clean.lastIndexOf(',') > clean.lastIndexOf('.') ? clean.replace(/\./g, '').replace(',', '.') : clean.replace(/,/g, '');
  else if (clean.includes(',')) clean = /,\d{1,2}$/.test(clean) ? clean.replace(/\./g, '').replace(',', '.') : clean.replace(/,/g, '');
  const value = Number(clean);
  return Number.isFinite(value) ? value : null;
}

export const money = (value: number) => value.toFixed(2).replace('.', ',');

const part = (base: number | null, rate: string | null | undefined, amount: string | null | undefined): number | null => {
  const typed = parseAmount(amount);
  if (typed !== null) return typed;
  const percent = parseAmount(rate);
  return base !== null && percent !== null ? Math.round(base * percent) / 100 : null;
};

/** The VAT of one line: typed, or its base times its rate when left empty. */
export const lineVat = (line: VatLine): number | null => part(parseAmount(line.base), line.rate, line.vat);

/** Base and VAT of a document with several rates: the sums of its lines. */
export function sumLines(lines: VatLine[]): { base: number; vat: number } {
  return { base: lines.reduce((sum, line) => sum + (parseAmount(line.base) ?? 0), 0), vat: lines.reduce((sum, line) => sum + (lineVat(line) ?? 0), 0) };
}

/** Starts the second rate: what was typed as the only rate becomes the first line. */
export function addVatLine(fields: InvoiceFields): InvoiceFields {
  const lines = fields.vatLines?.length ? fields.vatLines : [{ rate: fields.vatRate ?? '', base: fields.base ?? '', vat: fields.vat ?? '' }];
  return { ...fields, vatLines: [...lines, { rate: '', base: '', vat: '' }] };
}

/** Takes a line out; with one left the document goes back to the single base, rate and VAT. */
export function removeVatLine(fields: InvoiceFields, index: number): InvoiceFields {
  const lines = (fields.vatLines ?? []).filter((_, i) => i !== index);
  if (lines.length > 1) return { ...fields, vatLines: lines };
  const [only] = lines;
  return { ...fields, vatLines: [], base: only?.base ?? '', vatRate: only?.rate ?? '', vat: only?.vat ?? '' };
}

/** The VAT and the withholding as shown: typed, or worked out from the base and their rate when left empty. */
export function worked(fields: InvoiceFields): { vat: number | null; withholding: number | null } {
  if (fields.vatLines && fields.vatLines.length > 1) {
    const sums = sumLines(fields.vatLines), base = sums.base;
    return { vat: sums.vat, withholding: part(base, fields.withholdingRate, fields.withholding) };
  }
  const base = parseAmount(fields.base);
  return { vat: part(base, fields.vatRate, fields.vat), withholding: part(base, fields.withholdingRate, fields.withholding) };
}

/** The fields with the VAT and the withholding filled in where they were empty and can be worked out. */
export function withWorked(fields: InvoiceFields): InvoiceFields {
  const { vat, withholding } = worked(fields);
  if (fields.vatLines && fields.vatLines.length > 1)
    return { ...fields, base: money(sumLines(fields.vatLines).base), vat: money(vat ?? 0), vatRate: '',
      vatLines: fields.vatLines.map((line) => ({ ...line, vat: money(lineVat(line) ?? 0) })),
      withholding: parseAmount(fields.withholding) === null && withholding !== null ? money(withholding) : fields.withholding };
  return { ...fields, vat: parseAmount(fields.vat) === null && vat !== null ? money(vat) : fields.vat,
    withholding: parseAmount(fields.withholding) === null && withholding !== null ? money(withholding) : fields.withholding };
}

/** A warning (never a block) when base + VAT − withholding does not give the total by more than two cents. */
export function breakdownWarning(fields: InvoiceFields): string | null {
  const several = (fields.vatLines?.length ?? 0) > 1;
  const base = several ? sumLines(fields.vatLines ?? []).base : parseAmount(fields.base), total = parseAmount(fields.total);
  if (base === null || total === null) return null;
  const { vat, withholding } = worked(fields);
  const sum = base + (vat ?? 0) - (withholding ?? 0);
  return Math.abs(sum - total) > 0.02 ? `Base + IVA − IRPF suman ${money(sum)} y el total es ${money(total)}: revisa los importes.` : null;
}
