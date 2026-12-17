import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import axios from 'axios';
import { AdminRentalActivity, AdminRentalQueueEntry, AdminRentalRecord } from '../types';
import { api } from '../services/api';
import { BookingCard } from '../components/common/BookingCard';
import { Button } from '../components/common/Button';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { ArrowLeft, Calendar, MapPin, RefreshCw, ShieldAlert, XCircle } from 'lucide-react';

type View = 'all' | 'rentals' | 'queue' | 'legacy';
type Activity = { kind: 'rental'; record: AdminRentalRecord } | { kind: 'queue'; record: AdminRentalQueueEntry };

const rentalStatuses = ['pending', 'approved', 'active', 'completed', 'rejected', 'cancelled'];
const queueStatuses = ['waiting', 'notified', 'claimed', 'fulfilled', 'cancelled'];
const legacyStatuses = ['CONFIRMATION_PENDING', 'QUEUED', 'CONFIRMED', 'CANCELLED', 'EXPIRED'];

const labels: Record<string, string> = {
  pending: 'Pending owner approval',
  approved: 'Approved',
  active: 'Active rental',
  completed: 'Completed',
  rejected: 'Rejected',
  cancelled: 'Cancelled',
  waiting: 'In queue (FCFS)',
  notified: 'Farmer notified',
  claimed: 'Claimed',
  fulfilled: 'Fulfilled',
};

function statusLabel(status: string) { return labels[status] || status.replaceAll('_', ' '); }

function dateOnly(value: string) {
  return new Date(value).toLocaleDateString('en-IN', {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
  });
}

function timestamp(value: string) {
  // Server-created timestamps are UTC; SQLite/Postgres may omit the zone suffix.
  const zoned = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : value + 'Z';
  return new Date(zoned).toLocaleString('en-IN', {
    day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
  });
}

const money = (value: number) => value.toLocaleString('en-IN', { style: 'currency', currency: 'INR' });

function errorMessage(error: unknown, fallback: string) {
  if (axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string') return detail;
  }
  return error instanceof Error ? error.message : fallback;
}

const ActivityCard: React.FC<{
  activity: Activity;
  busy: boolean;
  onCancel: () => void;
}> = ({ activity, busy, onCancel }) => {
  const record = activity.record;
  const rental = activity.kind === 'rental' ? activity.record : null;
  const queue = activity.kind === 'queue' ? activity.record : null;
  const status = rental?.rental_status ?? queue!.queue_status;
  const id = rental?.rental_id ?? queue!.queue_id;
  const start = rental?.rental_start_date ?? queue!.requested_start_date;
  const end = rental?.rental_end_date ?? queue!.requested_end_date;
  const startTime = rental?.rental_start_time ?? queue?.requested_start_time;
  const endTime = rental?.rental_end_time ?? queue?.requested_end_time;
  const quantity = rental?.quantity_rented ?? queue!.requested_quantity;
  const canCancel = rental ? rental.can_cancel : ['waiting', 'notified'].includes(status);

  const statusStyle = ['approved', 'active', 'completed', 'notified', 'claimed', 'fulfilled'].includes(status)
    ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
    : status === 'pending' ? 'bg-amber-50 text-amber-800 border-amber-200'
    : status === 'waiting' ? 'bg-blue-50 text-blue-800 border-blue-200'
    : 'bg-slate-100 text-slate-700 border-slate-200';

  return (
    <article className="bg-white rounded-2xl border border-slate-200 p-5 shadow-2xs">
      <div className="flex flex-wrap justify-between items-start gap-3 pb-4 border-b border-slate-100">
        <div>
          <p className="text-xs font-mono text-slate-500">
            {rental ? 'Rental' : 'Queue'} #{id} · Requested {timestamp(record.created_at)}
          </p>
          <div className="flex flex-wrap items-center gap-2 mt-1">
            <h2 className="font-bold text-lg text-slate-900">{record.equipment_name || 'Equipment'}</h2>
            <span className="text-xs font-mono text-amber-800 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5">
              {record.equipment_reference || `Listing #${record.listing_id}`}
            </span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {queue?.queue_status === 'waiting' && (
            <span className="px-2.5 py-1 text-xs font-bold text-blue-800 bg-blue-50 border border-blue-200 rounded">
              Queue position #{queue.queue_position}
            </span>
          )}
          <span className={`px-2.5 py-1 rounded-full text-xs font-bold border ${statusStyle}`}>{statusLabel(status)}</span>
        </div>
      </div>
      <dl className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm bg-slate-50 border border-slate-100 rounded-xl p-4">
        <div>
          <dt className="text-xs text-slate-500 flex items-center gap-1"><Calendar className="w-3.5 h-3.5 text-emerald-600" /> Start date</dt>
          <dd className="font-semibold text-slate-900">{dateOnly(start)}{startTime ? ` · ${startTime.slice(0, 5)} IST` : ""}</dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 flex items-center gap-1"><Calendar className="w-3.5 h-3.5 text-emerald-600" /> End date</dt>
          <dd className="font-semibold text-slate-900">{dateOnly(end)}{endTime ? ` · ${endTime.slice(0, 5)} IST` : ""}</dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Requested by (farmer)</dt>
          <dd className="font-semibold text-slate-900">{record.farmer_name || `Farmer #${record.farmer_id}`}</dd>
          {record.farmer_phone && <dd className="text-xs text-slate-600">{record.farmer_phone}</dd>}
        </div>
        <div>
          <dt className="text-xs text-slate-500">Equipment owner</dt>
          <dd className="font-semibold text-slate-900">{record.owner_name}</dd>
          {record.owner_phone && <dd className="text-xs text-slate-600">{record.owner_phone}</dd>}
        </div>
        <div>
          <dt className="text-xs text-slate-500">Quantity</dt>
          <dd className="font-semibold text-slate-900">{quantity} unit(s)</dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500 flex items-center gap-1"><MapPin className="w-3.5 h-3.5" /> Location</dt>
          <dd className="font-semibold text-slate-900">{record.location || 'Not specified'}</dd>
        </div>
        {rental && <>
          <div><dt className="text-xs text-slate-500">Rental total</dt><dd className="font-semibold text-slate-900">{money(rental.total_amount)}</dd></div>
          <div><dt className="text-xs text-slate-500">Payment recorded</dt><dd className="font-semibold text-slate-900">{money(rental.paid_amount)}</dd></div>
        </>}
      </dl>
      {(canCancel || rental?.updated_at) && (
        <div className="flex flex-wrap justify-between items-center gap-3 mt-4">
          {rental?.updated_at ? <span className="text-xs text-slate-500">Last updated {timestamp(rental.updated_at)}</span> : <span />}
          {canCancel && (
            <Button size="sm" variant="outline" className="text-rose-700 border-rose-200 hover:bg-rose-50"
              disabled={busy} onClick={onCancel} leftIcon={<XCircle className="w-4 h-4" />}>
              {rental ? 'Cancel request' : 'Remove from queue'}
            </Button>
          )}
        </div>
      )}
    </article>
  );
};

export const AdminBookings: React.FC = () => {
  const [data, setData] = useState<AdminRentalActivity | null>(null);
  const [view, setView] = useState<View>('all');
  const [status, setStatus] = useState('ALL');
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const requestId = useRef(0);
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    const id = ++requestId.current;
    inFlight.current = true;
    setIsLoading(true);
    try {
      const result = await api.getAdminRentalActivity();
      if (requestId.current !== id) return;
      setData(result);
      setUpdatedAt(new Date());
      setError('');
    } catch (err) {
      if (requestId.current === id) setError(errorMessage(err, 'Could not load rental activity.'));
    } finally {
      if (requestId.current === id) {
        inFlight.current = false;
        setIsLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible' && !inFlight.current) void refresh();
    }, 15000);
    const onFocus = () => { if (!inFlight.current) void refresh(); };
    window.addEventListener('focus', onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', onFocus);
      ++requestId.current;
    };
  }, [refresh]);

  const runCancellation = async (message: string, operation: () => Promise<unknown>) => {
    if (busy || !window.confirm(message)) return;
    setBusy(true);
    setActionError('');
    try {
      await operation();
      await refresh();
    } catch (err) {
      setActionError(errorMessage(err, 'Could not cancel the record.'));
      await refresh();
    } finally {
      setBusy(false);
    }
  };

  const rentals = data?.rentals ?? [];
  const queue = data?.queue ?? [];
  const legacy = data?.legacy_bookings ?? [];
  const activity: Activity[] = [
    ...(view !== 'queue' ? rentals.map(record => ({ kind: 'rental' as const, record })) : []),
    ...(view !== 'rentals' ? queue.map(record => ({ kind: 'queue' as const, record })) : []),
  ];
  if (view === 'all') activity.sort((a, b) => b.record.created_at.localeCompare(a.record.created_at));
  const filtered = activity.filter(item => status === 'ALL' || (item.kind === 'rental'
    ? item.record.rental_status : item.record.queue_status) === status);
  const filteredLegacy = legacy.filter(item => status === 'ALL' || item.status === status);
  const statuses = view === 'legacy' ? legacyStatuses : view === 'rentals' ? rentalStatuses
    : view === 'queue' ? queueStatuses : [...new Set([...rentalStatuses, ...queueStatuses])];

  const tabs: { value: View; label: string; count: number }[] = [
    { value: 'all', label: 'All activity', count: rentals.length + queue.length },
    { value: 'rentals', label: 'Rental requests', count: rentals.length },
    { value: 'queue', label: 'Waiting list', count: queue.length },
    { value: 'legacy', label: 'Legacy bookings', count: legacy.length },
  ];

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-6">
      <Link to="/admin" className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-emerald-600">
        <ArrowLeft className="w-4 h-4" /> Back to Administrative Console
      </Link>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-bold text-purple-700 uppercase tracking-wider mb-1">
            <ShieldAlert className="w-4 h-4" /> Platform Queue Governance
          </div>
          <h1 className="text-3xl font-black text-slate-900 tracking-tight">FCFS Booking Queue Inspector</h1>
          <p className="mt-1 text-sm text-slate-500">Monitor rental requests, queue positions and booking progress across all farmers and equipment owners.</p>
        </div>
        <div className="flex flex-col items-end gap-1.5">
          <Button variant="outline" size="sm" onClick={() => void refresh()} disabled={isLoading}
            leftIcon={<RefreshCw className={`w-4 h-4 ${isLoading ? 'animate-spin' : ''}`} />}>Refresh</Button>
          {updatedAt && <span className="text-xs text-slate-500">Updated {updatedAt.toLocaleTimeString('en-IN')} · every 15s</span>}
        </div>
      </div>
      <div className="flex flex-wrap gap-2" aria-label="Activity type">
        {tabs.map(tab => (
          <button key={tab.value} onClick={() => { setView(tab.value); setStatus('ALL'); }}
            aria-pressed={view === tab.value}
            className={`px-3 py-2 rounded-lg text-sm font-semibold border transition ${view === tab.value
              ? 'bg-purple-600 border-purple-600 text-white' : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50'}`}>
            {tab.label} {data && <span className="ml-1 opacity-80">({tab.count})</span>}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap gap-2 items-center justify-between">
        <label className="flex items-center gap-2 text-sm text-slate-600">
          Status
          <select value={status} onChange={event => setStatus(event.target.value)}
            className="border border-slate-200 rounded-lg px-3 py-2 bg-white text-slate-800">
            <option value="ALL">All statuses</option>
            {statuses.map(value => <option key={value} value={value}>{statusLabel(value)}</option>)}
          </select>
        </label>
        {data && <span className="text-xs text-slate-500">{view === 'legacy' ? filteredLegacy.length : filtered.length} record(s)</span>}
      </div>
      {error && <div role="alert" className="border border-rose-200 bg-rose-50 text-rose-800 rounded-xl p-4 text-sm">{error}{data && ' Showing previously loaded data.'}</div>}
      {actionError && <div role="alert" className="border border-rose-200 bg-rose-50 text-rose-800 rounded-xl p-4 text-sm">{actionError}</div>}
      {view === 'legacy' && <p className="text-sm text-slate-500">Historical bookings from the previous rental system. New rental requests appear under All activity.</p>}
      {!data && isLoading ? <LoadingSpinner message="Loading platform rental activity..." />
        : data && (view === 'legacy' ? filteredLegacy.length === 0 : filtered.length === 0)
          ? <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center text-sm text-slate-500">No records match this view and status.</div>
          : data && <div className="space-y-4">
            {view === 'legacy' ? filteredLegacy.map(booking => (
              <BookingCard key={booking.id} booking={booking} isOwnerView
                onCancel={busy || !!error ? undefined : id => void runCancellation('Admin action: Cancel this historical booking?', () => api.cancelBooking(id))} />
            )) : filtered.map(item => (
              <ActivityCard key={item.kind === 'rental' ? `rental-${item.record.rental_id}` : `queue-${item.record.queue_id}`}
                activity={item} busy={busy || !!error}
                onCancel={() => item.kind === 'rental'
                  ? void runCancellation('Admin action: Cancel this rental request?', () => api.updateRentalStatus(item.record.rental_id, 'cancelled'))
                  : void runCancellation('Admin action: Remove this farmer from the waiting list?', () => api.leaveRentalQueue(item.record.queue_id))} />
            ))}
          </div>}
    </div>
  );
};
