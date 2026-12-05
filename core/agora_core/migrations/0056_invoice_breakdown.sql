-- The breakdown of a filed invoice, as reviewed by the user: number, VAT rate and withholding (base and VAT
-- were already kept). The quarterly register uses these rows as they are, without reading the file again.
ALTER TABLE invoice ADD COLUMN number TEXT CHECK (number IS NULL OR length(number) <= 40);
ALTER TABLE invoice ADD COLUMN vat_rate REAL CHECK (vat_rate IS NULL OR vat_rate BETWEEN 0 AND 1);
ALTER TABLE invoice ADD COLUMN withholding TEXT;
ALTER TABLE invoice ADD COLUMN withholding_rate REAL CHECK (withholding_rate IS NULL OR withholding_rate BETWEEN 0 AND 1);
