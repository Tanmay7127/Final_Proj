import React, { useState } from 'react';
import { Modal } from './Modal';
import { Button } from './Button';

type PaymentResult = { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string };
interface Props {
  isOpen: boolean; onClose: () => void; amount: number; orderId: string; keyId: string;
  onSuccess: (data: PaymentResult) => void | Promise<void>; onFailure?: (error: string) => void;
}
let loadingCheckout: Promise<void> | undefined;
function loadCheckout() {
  if ((window as any).Razorpay) return Promise.resolve();
  if (!loadingCheckout) loadingCheckout = new Promise<void>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://checkout.razorpay.com/v1/checkout.js';
    script.onload = () => resolve();
    script.onerror = () => { loadingCheckout = undefined; script.remove(); reject(new Error('Unable to load payment gateway.')); };
    document.head.appendChild(script);
  });
  return loadingCheckout;
}
export const RazorpayCheckoutModal: React.FC<Props> = ({isOpen, onClose, amount, orderId, keyId, onSuccess, onFailure}) => {
  const [busy, setBusy] = useState(false);
  const demo = import.meta.env.VITE_DEMO_MODE === 'true' && orderId.startsWith('order_demo_');
  const pay = async () => {
    setBusy(true);
    try {
      if (demo) {
        await onSuccess({razorpay_order_id: orderId, razorpay_payment_id: 'pay_demo_' + crypto.randomUUID(), razorpay_signature: 'demo'});
        setBusy(false);
        return;
      }
      if (!keyId || !orderId || orderId.startsWith('order_demo_')) throw new Error('Payment gateway is not configured.');
      await loadCheckout();
      const checkout = new (window as any).Razorpay({
        key: keyId, order_id: orderId, amount: Math.round(amount * 100), currency: 'INR', name: 'KrishiSetu',
        handler: async (data: PaymentResult) => { try { await onSuccess(data); } finally { setBusy(false); } },
        modal: { ondismiss: () => setBusy(false) },
      });
      checkout.on('payment.failed', () => { setBusy(false); onFailure?.('Payment failed. You can retry the existing order.'); });
      checkout.open();
    } catch (error) { setBusy(false); onFailure?.(error instanceof Error ? error.message : 'Payment could not be started.'); }
  };
  return <Modal isOpen={isOpen} onClose={onClose} title={demo ? 'Demo payment (no money charged)' : 'Secure payment'} maxWidth="md">
    <div className="space-y-4 p-3">
      <p className="text-sm text-slate-600">Amount payable</p>
      <p className="text-3xl font-bold">₹{amount.toLocaleString('en-IN')}</p>
      <Button isLoading={busy} onClick={pay}>{demo ? 'Simulate payment' : 'Continue to Razorpay'}</Button>
      <Button variant="outline" disabled={busy} onClick={onClose}>Close</Button>
    </div>
  </Modal>;
};
