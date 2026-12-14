// Identity from PSL's invoice layout. Payment instructions and tax never come from the sample.
export const INVOICE_SETTINGS = {
  templateLabel: 'PSL invoice v2',
  contactEmail: 'finance@theproductstudiohq.com',
  company: {
    name: 'PRODUCT STUDIO LIMITED',
    address: '10 BOU Towers, Admiralty Way, Lekki Phase 1, Lagos',
    registeredNumber: 'RC 7258064',
    taxId: '2522549558394',
  },
} as const;
