import type { Category, FiscalFolder, FolderKind, InvoiceFields, VatLine } from '../api/core';
import { addVatLine, breakdownWarning, lineVat, money, removeVatLine, sumLines, worked } from '../fiscal/invoice-breakdown';
import { ModernSelect } from '../ui/modern-select';

/** The total as the core writes it in the name (same rule as its `amount`): «1.234,5» → «1234,50». */
function shownTotal(value: string) {
  let text = value.replace(/[^\d,.-]/g, '');
  if (/^-?\d{1,3}(\.\d{3})+$/.test(text)) text = text.replace(/\./g, '');
  else if (text.includes(',') && text.includes('.')) text = text.lastIndexOf(',') > text.lastIndexOf('.') ? text.replace(/\./g, '').replace(',', '.') : text.replace(/,/g, '');
  else if (text.includes(',')) text = /,\d{1,2}$/.test(text) ? text.replace(/\./g, '').replace(',', '.') : text.replace(/,/g, '');
  const number = Number(text);
  return text && Number.isFinite(number) ? number.toFixed(2).replace('.', ',') : null;
}

/** Where the core will put it, from the fields as edited (the core decides; this is the same rule). */
export function place(fields: InvoiceFields, kind: FolderKind = 'autonomo', category: Category | null = null, suffix = '.pdf') {
  const match = /^(\d{4})-(\d{2})-\d{2}$/.exec(fields.issuedOn);
  if (!match) return null;
  const total = shownTotal(fields.total);
  // eslint-disable-next-line no-control-regex
  const supplier = fields.supplier.replace(/[\u0000-\u001f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/g, '').replace(/[/\\:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim().replace(/^\.+|\.+$/g, '').slice(0, 60) || 'Proveedor';
  if (!total) return null;
  const name = `${fields.issuedOn} ${supplier} ${total}${suffix}`;
  return kind === 'personal' ? `${category === 'compras' ? 'Compras' : 'Gastos'}/${match[1]}/${name}`
    : `Facturas Entrantes/${match[1]}/${Math.floor((Number(match[2]) - 1) / 3) + 1}T/${name}`;
}

/** The editable data of an invoice or receipt: who and when, then the breakdown (base, VAT, withholding, total). */
export function DocumentFields({ fields, onChange }: { fields: InvoiceFields; onChange: (fields: InvoiceFields) => void }) {
  const set = (key: keyof InvoiceFields) => (event: { target: { value: string } }) => onChange({ ...fields, [key]: event.target.value });
  const calc = worked(fields);
  const warning = breakdownWarning(fields);
  const lines = fields.vatLines ?? [];
  const several = lines.length > 1;
  const sums = sumLines(lines);
  const readOnly = (label: string, value: string) => <label className="field">{label}<input value={value} readOnly/></label>;
  const setLine = (index: number, key: keyof VatLine, value: string) =>
    onChange({ ...fields, vatLines: lines.map((line, i) => i === index ? { ...line, [key]: value } : line) });
  const field = (key: keyof InvoiceFields, label: string, extra: Record<string, unknown> = {}) =>
    <label className="field">{label}<input value={(fields[key] as string | null | undefined) ?? ''} onChange={set(key)} {...extra}/></label>;
  return <>
    <div className="fiscal-manual-grid">
      {field('supplier', 'Proveedor o comercio', { maxLength: 120 })}
      {field('taxId', 'NIF', { maxLength: 20 })}
      {field('number', 'Nº de factura', { maxLength: 40 })}
      {field('issuedOn', 'Fecha', { type: 'date' })}
      {several ? <>{readOnly('Base imponible (suma)', money(sums.base))}{readOnly('Cuota de IVA (suma)', money(sums.vat))}</> : <>
        {field('base', 'Base imponible', { inputMode: 'decimal', maxLength: 20 })}
        {field('vatRate', '% IVA', { inputMode: 'decimal', maxLength: 8 })}
        {field('vat', 'Cuota de IVA', { inputMode: 'decimal', maxLength: 20, placeholder: calc.vat !== null ? money(calc.vat) : '' })}
      </>}
      {field('withholdingRate', '% IRPF', { inputMode: 'decimal', maxLength: 8 })}
      {field('withholding', 'IRPF retenido', { inputMode: 'decimal', maxLength: 20, placeholder: calc.withholding !== null ? money(calc.withholding) : '' })}
      {field('total', 'Total', { inputMode: 'decimal', maxLength: 20 })}
      {field('currency', 'Moneda', { maxLength: 3 })}
    </div>
    {several && <div className="fiscal-vat-lines" role="group" aria-label="Tipos de IVA">
      {lines.map((line, index) => <div className="fiscal-vat-line" key={index}>
        <label className="field">Base imponible<input inputMode="decimal" maxLength={20} value={line.base} onChange={(event) => setLine(index, 'base', event.target.value)}/></label>
        <label className="field">% IVA<input inputMode="decimal" maxLength={8} value={line.rate} onChange={(event) => setLine(index, 'rate', event.target.value)}/></label>
        <label className="field">Cuota de IVA<input inputMode="decimal" maxLength={20} value={line.vat} placeholder={lineVat(line) !== null ? money(lineVat(line) ?? 0) : ''} onChange={(event) => setLine(index, 'vat', event.target.value)}/></label>
        <button type="button" className="button" onClick={() => onChange(removeVatLine(fields, index))}>Quitar</button>
      </div>)}
    </div>}
    <div className="fiscal-vat-actions"><button type="button" className="button" onClick={() => onChange(addVatLine(fields))}>Añadir tipo de IVA</button></div>
    {warning && <p className="fiscal-warning" role="status">{warning}</p>}
  </>;
}

/** Which fiscal folder it goes to and, in a personal one, whether it is an expense or a purchase. */
export function FolderChoice({ folders, folderId, category, onFolder, onCategory }: {
  folders: FiscalFolder[]; folderId: number | null; category: Category | null; onFolder: (id: number) => void; onCategory: (category: Category) => void;
}) {
  const folder = folders.find(item => item.id === folderId);
  return <div className="mail-account-fields">
    <label className="field">Carpeta<ModernSelect value={folderId ? String(folderId) : ''} onChange={value => onFolder(Number(value))}
      options={[...(folderId ? [] : [{ value: '', label: 'Elige una carpeta' }]), ...folders.map(item => ({ value: String(item.id), label: item.name }))]}/></label>
    {folder?.kind === 'personal' && <label className="field">Es un<ModernSelect value={category ?? ''} onChange={value => onCategory(value as Category)}
      options={[...(category ? [] : [{ value: '', label: 'Elige' }]), { value: 'gastos', label: 'Gasto' }, { value: 'compras', label: 'Compra' }]}/></label>}
  </div>;
}
