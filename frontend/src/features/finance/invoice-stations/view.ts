'use client';

// 14 Dec 2026 (F01 board 5): "Correct this invoice" sits in the work page's More menu and opens the correction page in place of the
// stations (no station row). The work page holds whether it is open; the invoice stations read it here.
import { createContext, useContext } from 'react';

export type InvoiceView = { correcting: boolean; setCorrecting: (open: boolean) => void };

export const InvoiceViewContext = createContext<InvoiceView>({ correcting: false, setCorrecting: () => {} });
export const useInvoiceView = () => useContext(InvoiceViewContext);
