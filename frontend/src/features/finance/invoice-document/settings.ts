// The printed invoice's fixed values, in one place. Every figure here is a DEMO value taken from PSL's own sample invoice
// (docs/templates/invoice/PSL-ITOPS-AUG2026-0006.pdf, 3 Dec 2026). None is configured PSL policy until Finance sets it in the
// reviewed policy configuration; the bank is the sample's test account, not a real one.
export const INVOICE_SETTINGS = {
  templateLabel: 'PSL invoice template v1 (from PSL sample, 3 Dec 2026)',
  // VAT as hundredths of a percent (750 = 7.5%), applied to the stage's gross amount to split it into subtotal and VAT.
  vatBasisPoints: 750,
  bank: { name: 'Sandbox Bank', accountName: 'Invoicr Test Account', number: '0000000000' },
  contactEmail: 'finance@theproductstudiohq.com',
  company: {
    name: 'PRODUCT STUDIO LIMITED',
    address: '10 BOU Towers, Admiralty Way, Lekki Phase 1, Lagos',
    registeredNumber: 'RC 7258064',
    taxId: '2522549558394',
  },
} as const;
