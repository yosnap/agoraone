-- A document with several VAT rates (a ticket with food at 10 % and drinks at 21 %): its lines as JSON
-- [{rate, base, vat}], rate as a fraction. Base and VAT of the invoice are the sums of the lines.
ALTER TABLE invoice ADD COLUMN vat_lines TEXT;
