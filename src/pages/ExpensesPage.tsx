import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import {
  Ban,
  BarChart3,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  History,
  Loader2,
  Lock,
  Paperclip,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  Trash2,
  Upload,
  Wallet,
} from 'lucide-react';
import { env } from '../config/env';
import { api } from '../services/api';
import {
  expensesApi,
  type ExpenseCategory,
  type ExpenseItem,
  type ExpensePaymentMode,
  type ExpenseReceipt,
  type ExpenseRoomScope,
  type ExpenseSummary,
} from '../services/expensesApi';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { PAYMENT_MODE_LABELS, type Room } from '../types';
import { formatDateDDMMYYYY, getTodayIST } from '../utils/dates';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { DateInput } from '../components/ui/DateInput';
import { EmptyState } from '../components/ui/EmptyState';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { Input } from '../components/ui/Input';
import { Modal } from '../components/ui/Modal';
import { PinnedWidgetsSection } from '../components/analytics/PinnedWidgetsSection';

const PAYMENT_MODES: ExpensePaymentMode[] = ['cash', 'upi', 'card', 'bank_transfer', 'other'];

export function ExpensesPage() {
  const { isAdmin, user } = useAuth();
  const { showToast } = useToast();
  const today = getTodayIST();

  const [tab, setTab] = useState<'list' | 'summary' | 'analytics' | 'categories'>('list');
  const [categories, setCategories] = useState<ExpenseCategory[]>([]);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [expenses, setExpenses] = useState<ExpenseItem[]>([]);
  const [summary, setSummary] = useState<ExpenseSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [filterYear, setFilterYear] = useState('');
  const [filterMonth, setFilterMonth] = useState('');
  const [filterCategory, setFilterCategory] = useState('');
  const [filterScope, setFilterScope] = useState('');
  const [search, setSearch] = useState('');

  // Add / Edit modal
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<ExpenseItem | null>(null);
  const [expenseDate, setExpenseDate] = useState(today);
  const [categoryId, setCategoryId] = useState('');
  const [roomScope, setRoomScope] = useState<ExpenseRoomScope>('general');
  const [selectedRoomIds, setSelectedRoomIds] = useState<string[]>([]);
  const [customType, setCustomType] = useState('');
  const [vendorName, setVendorName] = useState('');
  const [description, setDescription] = useState('');
  const [amount, setAmount] = useState('');
  const [paymentMode, setPaymentMode] = useState<ExpensePaymentMode>('cash');
  const [notes, setNotes] = useState('');
  const [assetName, setAssetName] = useState('');
  const [assetLife, setAssetLife] = useState('');
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Receipts modal
  const [receiptTarget, setReceiptTarget] = useState<ExpenseItem | null>(null);
  const [receipts, setReceipts] = useState<ExpenseReceipt[]>([]);
  const [loadingReceipts, setLoadingReceipts] = useState(false);
  const [uploadingReceipt, setUploadingReceipt] = useState(false);
  const replaceIdRef = useRef<string | undefined>(undefined);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Return / Void modals
  const [reasonAction, setReasonAction] = useState<{ mode: 'return' | 'void'; expense: ExpenseItem } | null>(null);
  const [reasonText, setReasonText] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);

  // History modal
  const [historyTarget, setHistoryTarget] = useState<ExpenseItem | null>(null);

  // Admin add category
  const [newCatName, setNewCatName] = useState('');
  const [newCatAllowStaff, setNewCatAllowStaff] = useState(false);

  const loadAll = useCallback(async () => {
    if (env.useMockApi) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const filters = {
        year: filterYear ? Number(filterYear) : undefined,
        month: filterMonth ? Number(filterMonth) : undefined,
        categoryId: filterCategory || undefined,
        roomScope: (filterScope as ExpenseRoomScope) || undefined,
        q: search.trim() || undefined,
      };
      const [catList, roomList, expList, sumData] = await Promise.all([
        expensesApi.listCategories(isAdmin && tab === 'categories'),
        api.getRooms(),
        expensesApi.listExpenses(filters),
        expensesApi.getSummary(filters),
      ]);
      setCategories(catList);
      setRooms(roomList);
      setExpenses(expList);
      setSummary(sumData);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load expenses.');
    } finally {
      setLoading(false);
    }
  }, [filterYear, filterMonth, filterCategory, filterScope, search, isAdmin, tab]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const activeCategories = useMemo(
    () => categories.filter((c) => c.isActive),
    [categories],
  );
  const selectedCategoryObj = activeCategories.find((c) => c.id === categoryId);

  const openAdd = () => {
    setEditing(null);
    setExpenseDate(today);
    setCategoryId(activeCategories[0]?.id ?? '');
    setRoomScope('general');
    setSelectedRoomIds([]);
    setCustomType('');
    setVendorName('');
    setDescription('');
    setAmount('');
    setPaymentMode('cash');
    setNotes('');
    setAssetName('');
    setAssetLife('');
    setFormError(null);
    setFormOpen(true);
  };

  const openEdit = (exp: ExpenseItem) => {
    setEditing(exp);
    setExpenseDate(exp.expenseDate);
    setCategoryId(exp.categoryId);
    setRoomScope(exp.roomScope);
    setSelectedRoomIds(exp.roomIds);
    setCustomType(exp.customType || '');
    setVendorName(exp.vendorName || '');
    setDescription(exp.description);
    setAmount(exp.amount);
    setPaymentMode(exp.paymentMode);
    setNotes(exp.notes || '');
    setAssetName(exp.fixedAssetDetails?.assetName || '');
    setAssetLife(
      exp.fixedAssetDetails?.usefulLifeMonths ? String(exp.fixedAssetDetails.usefulLifeMonths) : '',
    );
    setFormError(null);
    setFormOpen(true);
  };

  const handleSaveExpense = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const numAmt = Number(amount);
    if (!categoryId) {
      setFormError('Select a category.');
      return;
    }
    if (!description.trim()) {
      setFormError('Description is required.');
      return;
    }
    if (!Number.isFinite(numAmt) || numAmt <= 0) {
      setFormError('Amount must be greater than ₹0.');
      return;
    }
    if (roomScope === 'single_room' && selectedRoomIds.length !== 1) {
      setFormError('Select exactly 1 room.');
      return;
    }
    if (roomScope === 'multiple_rooms' && selectedRoomIds.length < 2) {
      setFormError('Select at least 2 rooms.');
      return;
    }

    const fixedDetails =
      selectedCategoryObj?.kind === 'asset_purchase' && assetName.trim()
        ? {
            assetName: assetName.trim(),
            usefulLifeMonths: assetLife ? Math.max(1, Math.floor(Number(assetLife))) : undefined,
          }
        : undefined;

    setSaving(true);
    try {
      if (editing) {
        await expensesApi.updateExpense(editing.id, {
          expenseDate,
          categoryId,
          roomScope,
          roomId: roomScope === 'single_room' ? selectedRoomIds[0] : undefined,
          roomIds: roomScope === 'multiple_rooms' ? selectedRoomIds : roomScope === 'single_room' ? [selectedRoomIds[0]] : [],
          customType: customType.trim() || undefined,
          vendorName: vendorName.trim() || undefined,
          description: description.trim(),
          amount: numAmt,
          paymentMode,
          notes: notes.trim() || undefined,
          fixedAssetDetails: fixedDetails,
        });
        showToast('Expense updated.', 'success');
      } else {
        await expensesApi.createExpense({
          expenseDate,
          categoryId,
          roomScope,
          roomId: roomScope === 'single_room' ? selectedRoomIds[0] : undefined,
          roomIds: roomScope === 'multiple_rooms' ? selectedRoomIds : [],
          customType: customType.trim() || undefined,
          vendorName: vendorName.trim() || undefined,
          description: description.trim(),
          amount: numAmt,
          paymentMode,
          notes: notes.trim() || undefined,
          fixedAssetDetails: fixedDetails,
        });
        showToast('Expense recorded.', 'success');
      }
      setFormOpen(false);
      await loadAll();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Unable to save expense.');
    } finally {
      setSaving(false);
    }
  };

  const openReceipts = async (exp: ExpenseItem) => {
    setReceiptTarget(exp);
    setReceipts([]);
    setLoadingReceipts(true);
    try {
      const list = await expensesApi.listReceipts(exp.id);
      setReceipts(list);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not load receipts.', 'error');
    } finally {
      setLoadingReceipts(false);
    }
  };

  const handleFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !receiptTarget) return;
    setUploadingReceipt(true);
    try {
      await expensesApi.uploadReceipt(receiptTarget.id, file, replaceIdRef.current);
      replaceIdRef.current = undefined;
      showToast('Receipt uploaded privately.', 'success');
      const list = await expensesApi.listReceipts(receiptTarget.id);
      setReceipts(list);
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Upload failed.', 'error');
    } finally {
      setUploadingReceipt(false);
    }
  };

  const handleDownloadReceipt = async (expId: string, rcpt: ExpenseReceipt) => {
    try {
      const blob = await expensesApi.downloadReceipt(expId, rcpt.id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = rcpt.originalFilename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Download failed.', 'error');
    }
  };

  const handleRemoveReceipt = async (expId: string, rcpt: ExpenseReceipt) => {
    try {
      await expensesApi.removeReceipt(expId, rcpt.id);
      showToast('Receipt removed (kept in history).', 'info');
      setReceipts(await expensesApi.listReceipts(expId));
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not remove receipt.', 'error');
    }
  };

  const handleVerify = async (exp: ExpenseItem) => {
    setBusyId(exp.id);
    try {
      await expensesApi.verifyExpense(exp.id);
      showToast(`Verified & locked ${exp.expenseCode}.`, 'success');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Verification failed.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleConfirmReasonAction = async () => {
    if (!reasonAction) return;
    if (!reasonText.trim()) {
      showToast('A reason is required.', 'error');
      return;
    }
    setBusyId(reasonAction.expense.id);
    try {
      if (reasonAction.mode === 'return') {
        await expensesApi.returnExpense(reasonAction.expense.id, reasonText.trim());
        showToast(`Returned ${reasonAction.expense.expenseCode} for correction.`, 'info');
      } else {
        await expensesApi.voidExpense(reasonAction.expense.id, reasonText.trim());
        showToast(`Voided ${reasonAction.expense.expenseCode}.`, 'info');
      }
      setReasonAction(null);
      setReasonText('');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Action failed.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleExport = async () => {
    try {
      const blob = await expensesApi.exportExcel({
        year: filterYear ? Number(filterYear) : undefined,
        month: filterMonth ? Number(filterMonth) : undefined,
        categoryId: filterCategory || undefined,
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `hotel-expenses-${filterYear || 'all'}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
      showToast('Expenses Excel exported.', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Export failed.', 'error');
    }
  };

  const handleToggleStaffPerm = async (cat: ExpenseCategory) => {
    try {
      await expensesApi.updateCategory(cat.id, { allowStaff: !cat.allowStaff });
      showToast(`${cat.name}: Staff ${!cat.allowStaff ? 'allowed' : 'restricted'}.`, 'success');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Permission update failed.', 'error');
    }
  };

  const handleAddCategory = async (e: FormEvent) => {
    e.preventDefault();
    if (!newCatName.trim()) return;
    try {
      await expensesApi.createCategory({ name: newCatName.trim(), allowStaff: newCatAllowStaff });
      setNewCatName('');
      setNewCatAllowStaff(false);
      showToast('Category added.', 'success');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not add category.', 'error');
    }
  };

  if (env.useMockApi) {
    return (
      <Card className="p-6 text-sm text-slate-600">
        The Expenses module runs on the FastAPI backend. Start with{' '}
        <code className="rounded bg-slate-100 px-1.5 py-0.5">VITE_USE_MOCK_API=false</code>.
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Expenses</h1>
          <p className="mt-1 text-sm text-slate-500">
            {isAdmin
              ? 'Manage all 22 categories, verify/lock entries, void with reason, and review private receipts.'
              : 'Add and track your own expenses across permitted categories. Verified expenses are locked.'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {isAdmin && (
            <Link
              to="/analytics?category=expenses"
              className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-teal-200 bg-teal-50 px-3.5 text-sm font-medium text-teal-800 transition hover:bg-teal-100"
            >
              <BarChart3 className="h-4 w-4" />
              Expense Analytics
            </Link>
          )}
          <Button variant="secondary" onClick={() => void handleExport()}>
            <FileSpreadsheet className="h-4 w-4" />
            Export Excel
          </Button>
          <Button onClick={openAdd}>
            <Plus className="h-4 w-4" />
            Add Expense
          </Button>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {[
          { key: 'list', label: 'Expenses List' },
          { key: 'summary', label: 'Summary & Breakdown' },
          ...(isAdmin ? [{ key: 'analytics', label: 'Analytics Widgets' }] : []),
          ...(isAdmin ? [{ key: 'categories', label: 'Categories & Permissions' }] : []),
        ].map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key as 'list' | 'summary' | 'analytics' | 'categories')}
            className={`min-h-9 cursor-pointer rounded-lg px-3.5 text-sm font-medium transition ${
              tab === t.key
                ? 'bg-teal-700 text-white shadow-xs'
                : 'bg-white text-slate-600 ring-1 ring-inset ring-slate-200 hover:bg-slate-50'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadAll()} />}

      {/* Summary KPI Cards */}
      {summary && (
        <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Card className="p-4">
            <p className="text-xs font-semibold text-slate-500 uppercase">Total Active</p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-slate-900">₹{summary.totalAmount}</p>
            <p className="text-xs text-slate-500">{summary.count} active · {summary.voidedCount} voided (excl.)</p>
          </Card>
          <Card className="border-emerald-200 bg-emerald-50/70 p-4">
            <p className="text-xs font-semibold text-emerald-700 uppercase">Verified</p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-emerald-800">₹{summary.verifiedAmount}</p>
          </Card>
          <Card className="border-amber-200 bg-amber-50/70 p-4">
            <p className="text-xs font-semibold text-amber-800 uppercase">Pending</p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-amber-900">₹{summary.pendingAmount}</p>
          </Card>
          <Card className="border-rose-200 bg-rose-50/70 p-4">
            <p className="text-xs font-semibold text-rose-700 uppercase">Returned</p>
            <p className="mt-1 text-2xl font-bold tabular-nums text-rose-800">₹{summary.returnedAmount}</p>
          </Card>
        </section>
      )}

      {/* Filters */}
      {tab !== 'categories' && (
        <Card className="p-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="relative">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search vendor / note / code..."
                className="min-h-10 w-full rounded-lg border border-slate-300 bg-white pr-3 pl-9 text-sm focus:border-teal-600 focus:outline-none"
              />
            </div>
            <select
              value={filterYear}
              onChange={(e) => setFilterYear(e.target.value)}
              className="min-h-10 rounded-lg border border-slate-300 bg-white px-3 text-sm"
            >
              <option value="">All Years</option>
              {[2025, 2026, 2027, 2028].map((y) => (
                <option key={y} value={y}>{y}</option>
              ))}
            </select>
            <select
              value={filterMonth}
              onChange={(e) => setFilterMonth(e.target.value)}
              className="min-h-10 rounded-lg border border-slate-300 bg-white px-3 text-sm"
            >
              <option value="">All Months</option>
              {Array.from({ length: 12 }, (_, i) => i + 1).map((m) => (
                <option key={m} value={m}>{String(m).padStart(2, '0')}</option>
              ))}
            </select>
            <select
              value={filterCategory}
              onChange={(e) => setFilterCategory(e.target.value)}
              className="min-h-10 rounded-lg border border-slate-300 bg-white px-3 text-sm"
            >
              <option value="">All Categories</option>
              {activeCategories.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
            <select
              value={filterScope}
              onChange={(e) => setFilterScope(e.target.value)}
              className="min-h-10 rounded-lg border border-slate-300 bg-white px-3 text-sm"
            >
              <option value="">All Scopes</option>
              <option value="general">General</option>
              <option value="single_room">Single Room</option>
              <option value="multiple_rooms">Multiple Rooms</option>
            </select>
          </div>
        </Card>
      )}

      {/* TAB: Expenses List */}
      {tab === 'list' && (
        loading ? (
          <Card className="flex min-h-40 items-center justify-center p-8">
            <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
          </Card>
        ) : expenses.length === 0 ? (
          <Card className="p-8">
            <EmptyState
              icon={Wallet}
              title="No expenses found"
              description="Click 'Add Expense' to record your first entry."
            />
          </Card>
        ) : (
          <Card className="overflow-hidden">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-left text-xs font-semibold tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-4 py-3">Date / Code</th>
                    <th className="px-4 py-3">Category &amp; Room</th>
                    <th className="px-4 py-3">Details</th>
                    <th className="px-4 py-3 text-right">Amount</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {expenses.map((exp) => {
                    const isOwner = exp.createdById === user?.id;
                    const canEdit =
                      exp.status !== 'voided' && (isAdmin || (isOwner && !exp.isLocked));
                    return (
                      <tr key={exp.id} className={exp.status === 'voided' ? 'bg-slate-50/70 opacity-75' : ''}>
                        <td className="px-4 py-3 whitespace-nowrap">
                          <p className="font-semibold tabular-nums text-slate-900">
                            {formatDateDDMMYYYY(exp.expenseDate)}
                          </p>
                          <p className="text-xs text-slate-500 tabular-nums">{exp.expenseCode}</p>
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-medium text-slate-900">{exp.categoryName}</p>
                          {exp.customType && (
                            <p className="text-xs text-teal-700">{exp.customType}</p>
                          )}
                          <p className="text-xs text-slate-500">
                            {exp.roomNumbers.length > 0
                              ? `Room ${exp.roomNumbers.join(', ')}`
                              : 'General'}
                          </p>
                        </td>
                        <td className="px-4 py-3 max-w-xs">
                          <p className="font-medium text-slate-900">{exp.description}</p>
                          {exp.vendorName && <p className="text-xs text-slate-500">{exp.vendorName}</p>}
                          <p className="text-[11px] text-slate-400">
                            By {exp.createdByName} ({exp.createdByRole}) · {PAYMENT_MODE_LABELS[exp.paymentMode]}
                          </p>
                          {exp.returnReason && exp.verificationStatus === 'returned' && (
                            <p className="mt-1 text-xs font-medium text-rose-700">
                              Returned: {exp.returnReason}
                            </p>
                          )}
                          {exp.voidReason && exp.status === 'voided' && (
                            <p className="mt-1 text-xs font-medium text-slate-600">
                              Voided: {exp.voidReason}
                            </p>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right font-bold tabular-nums whitespace-nowrap text-slate-900">
                          ₹{exp.amount}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap">
                          {exp.status === 'voided' ? (
                            <Badge tone="slate">Voided</Badge>
                          ) : exp.verificationStatus === 'verified' ? (
                            <Badge tone="green">
                              <Lock className="h-3 w-3" /> Verified
                            </Badge>
                          ) : exp.verificationStatus === 'returned' ? (
                            <Badge tone="rose">Returned</Badge>
                          ) : (
                            <Badge tone="amber">Pending</Badge>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1">
                            <Button
                              size="sm"
                              variant="ghost"
                              title="Receipts"
                              onClick={() => void openReceipts(exp)}
                            >
                              <Paperclip className="h-3.5 w-3.5" />
                              <span className="tabular-nums text-xs">{exp.receiptCount}</span>
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              title="History"
                              onClick={() => setHistoryTarget(exp)}
                            >
                              <History className="h-3.5 w-3.5" />
                            </Button>
                            {canEdit && (
                              <Button
                                size="sm"
                                variant="ghost"
                                title="Edit"
                                onClick={() => openEdit(exp)}
                              >
                                <Pencil className="h-3.5 w-3.5" />
                              </Button>
                            )}
                            {isAdmin && exp.status !== 'voided' && exp.verificationStatus !== 'verified' && (
                              <Button
                                size="sm"
                                variant="ghost"
                                title="Verify & Lock"
                                disabled={busyId === exp.id}
                                onClick={() => void handleVerify(exp)}
                                className="text-emerald-700 hover:bg-emerald-50"
                              >
                                <CheckCircle2 className="h-3.5 w-3.5" />
                              </Button>
                            )}
                            {isAdmin && exp.status !== 'voided' && (
                              <>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  title="Return for Correction"
                                  onClick={() => {
                                    setReasonAction({ mode: 'return', expense: exp });
                                    setReasonText('');
                                  }}
                                  className="text-amber-700 hover:bg-amber-50"
                                >
                                  <RotateCcw className="h-3.5 w-3.5" />
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  title="Void Expense"
                                  onClick={() => {
                                    setReasonAction({ mode: 'void', expense: exp });
                                    setReasonText('');
                                  }}
                                  className="text-rose-700 hover:bg-rose-50"
                                >
                                  <Ban className="h-3.5 w-3.5" />
                                </Button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>
        )
      )}

      {/* TAB: Summary & Breakdown */}
      {tab === 'summary' && summary && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <Card className="overflow-hidden">
            <div className="border-b border-slate-200 bg-slate-50 px-5 py-3 text-sm font-bold text-slate-900">
              Category Breakdown (Active Only)
            </div>
            <table className="min-w-full divide-y divide-slate-100 text-sm">
              <tbody className="divide-y divide-slate-100">
                {summary.byCategory.length === 0 ? (
                  <tr>
                    <td className="px-5 py-6 text-center text-xs text-slate-500">No active expenses.</td>
                  </tr>
                ) : (
                  summary.byCategory.map((c) => (
                    <tr key={c.categoryId}>
                      <td className="px-5 py-3 font-medium text-slate-900">{c.categoryName}</td>
                      <td className="px-3 py-3 text-xs text-slate-500 tabular-nums">{c.count}</td>
                      <td className="px-5 py-3 text-right font-bold tabular-nums text-slate-900">₹{c.total}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </Card>
          <Card className="overflow-hidden">
            <div className="border-b border-slate-200 bg-slate-50 px-5 py-3 text-sm font-bold text-slate-900">
              Monthly Totals (Active Only)
            </div>
            <table className="min-w-full divide-y divide-slate-100 text-sm">
              <tbody className="divide-y divide-slate-100">
                {summary.byMonth.length === 0 ? (
                  <tr>
                    <td className="px-5 py-6 text-center text-xs text-slate-500">No active expenses.</td>
                  </tr>
                ) : (
                  summary.byMonth.map((m) => (
                    <tr key={m.yearMonth}>
                      <td className="px-5 py-3 font-medium tabular-nums text-slate-900">{m.yearMonth}</td>
                      <td className="px-3 py-3 text-xs text-slate-500 tabular-nums">{m.count}</td>
                      <td className="px-5 py-3 text-right font-bold tabular-nums text-slate-900">₹{m.total}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </Card>
        </div>
      )}

      {/* TAB: Admin Categories & Permissions */}
      {tab === 'analytics' && isAdmin && (
        <PinnedWidgetsSection
          page="expenses"
          title="Expense Analytics Widgets"
          subtitle="Placeholder previews auto-switch to live data once Expenses are finalized. Pin any charts you want here."
          analyticsLinkTo="/analytics?category=expenses"
          analyticsLinkLabel="All Expense Charts"
          defaultCategoryFilter="expenses"
        />
      )}

      {tab === 'categories' && isAdmin && (
        <div className="space-y-4">
          <Card className="p-4">
            <form onSubmit={handleAddCategory} className="flex flex-wrap items-end gap-3">
              <div className="min-w-[220px] flex-1">
                <Input
                  label="Add Custom Category"
                  value={newCatName}
                  onChange={(e) => setNewCatName(e.target.value)}
                  placeholder="e.g. Garden Maintenance"
                />
              </div>
              <label className="mb-2 flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-700">
                <input
                  type="checkbox"
                  checked={newCatAllowStaff}
                  onChange={(e) => setNewCatAllowStaff(e.target.checked)}
                />
                Allow Staff
              </label>
              <Button type="submit" size="sm">Add Category</Button>
            </form>
          </Card>

          <Card className="overflow-hidden">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-5 py-3">Category</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-5 py-3 text-right">Staff Access</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {categories.map((cat) => (
                  <tr key={cat.id} className={cat.isActive ? '' : 'bg-slate-50 text-slate-400'}>
                    <td className="px-5 py-3 font-medium">{cat.name}</td>
                    <td className="px-4 py-3">
                      <Badge tone={cat.isActive ? 'green' : 'slate'}>
                        {cat.isActive ? 'Active' : 'Inactive (legacy)'}
                      </Badge>
                    </td>
                    <td className="px-5 py-3 text-right">
                      {cat.isActive && (
                        <Button
                          size="sm"
                          variant={cat.allowStaff ? 'primary' : 'secondary'}
                          onClick={() => void handleToggleStaffPerm(cat)}
                        >
                          {cat.allowStaff ? 'Admin + Staff' : 'Admin Only'}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      )}

      {/* Add / Edit Expense Modal */}
      <Modal
        open={formOpen}
        onClose={() => !saving && setFormOpen(false)}
        title={editing ? `Edit Expense · ${editing.expenseCode}` : 'Add Expense'}
        description="Amounts are saved in integer paise. Existing rooms are linked read-only."
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleSaveExpense} className="space-y-3.5" noValidate>
          {formError && <ErrorBanner message={formError} />}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <DateInput label="Expense Date" value={expenseDate} onChange={setExpenseDate} required />
            <div className="space-y-1.5">
              <label htmlFor="exp-cat" className="block text-sm font-medium text-slate-700">
                Category<span className="ml-0.5 text-rose-600">*</span>
              </label>
              <select
                id="exp-cat"
                value={categoryId}
                onChange={(e) => setCategoryId(e.target.value)}
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
                required
              >
                {activeCategories.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Input
              label="Amount (₹)"
              type="number"
              min="0.01"
              step="0.01"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              required
            />
            <div className="space-y-1.5">
              <label htmlFor="exp-mode" className="block text-sm font-medium text-slate-700">
                Payment Mode
              </label>
              <select
                id="exp-mode"
                value={paymentMode}
                onChange={(e) => setPaymentMode(e.target.value as ExpensePaymentMode)}
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
              >
                {PAYMENT_MODES.map((m) => (
                  <option key={m} value={m}>{PAYMENT_MODE_LABELS[m]}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
            <div className="flex flex-wrap gap-2 text-xs">
              {(['general', 'single_room', 'multiple_rooms'] as ExpenseRoomScope[]).map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => {
                    setRoomScope(s);
                    setSelectedRoomIds([]);
                  }}
                  className={`cursor-pointer rounded-md px-3 py-1.5 font-semibold ${
                    roomScope === s ? 'bg-teal-700 text-white' : 'bg-white text-slate-600 ring-1 ring-slate-200'
                  }`}
                >
                  {s === 'general' ? 'General' : s === 'single_room' ? 'Single Room' : 'Multiple Rooms'}
                </button>
              ))}
            </div>
            {roomScope !== 'general' && (
              <div className="grid max-h-32 grid-cols-3 gap-1.5 overflow-y-auto pt-1 sm:grid-cols-4">
                {rooms.map((r) => {
                  const checked = selectedRoomIds.includes(r.id);
                  return (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => {
                        if (roomScope === 'single_room') {
                          setSelectedRoomIds([r.id]);
                        } else {
                          setSelectedRoomIds((prev) =>
                            prev.includes(r.id) ? prev.filter((x) => x !== r.id) : [...prev, r.id],
                          );
                        }
                      }}
                      className={`cursor-pointer rounded-md px-2 py-1 text-xs font-semibold tabular-nums ${
                        checked
                          ? 'bg-teal-100 text-teal-900 ring-1 ring-teal-600'
                          : 'bg-white text-slate-700 ring-1 ring-slate-200'
                      }`}
                    >
                      {r.number}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <Input
            label="Description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            required
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Input
              label="Vendor (optional)"
              value={vendorName}
              onChange={(e) => setVendorName(e.target.value)}
            />
            <Input
              label="Custom Type (optional)"
              value={customType}
              onChange={(e) => setCustomType(e.target.value)}
              placeholder="e.g. Festival Decor"
            />
          </div>

          {selectedCategoryObj?.kind === 'asset_purchase' && (
            <div className="grid grid-cols-1 gap-3 rounded-xl border border-teal-200 bg-teal-50/50 p-3 sm:grid-cols-2">
              <Input
                label="Asset Name"
                value={assetName}
                onChange={(e) => setAssetName(e.target.value)}
                placeholder="e.g. Split AC 1.5T"
              />
              <Input
                label="Useful Life (months)"
                type="number"
                min="1"
                value={assetLife}
                onChange={(e) => setAssetLife(e.target.value)}
                placeholder="60"
              />
            </div>
          )}

          <Input
            label="Notes (optional)"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
          <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
            <Button variant="secondary" onClick={() => setFormOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" isLoading={saving}>
              {editing ? 'Save Changes' : 'Save Expense'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Private Receipts Modal */}
      <Modal
        open={Boolean(receiptTarget)}
        onClose={() => setReceiptTarget(null)}
        title={`Receipts · ${receiptTarget?.expenseCode ?? ''}`}
        description="Stored privately outside Git & public web folders. Replaced/removed files remain in history."
        maxWidthClass="max-w-lg"
      >
        {receiptTarget && (
          <div className="space-y-4">
            <input
              ref={fileInputRef}
              type="file"
              accept=".jpg,.jpeg,.png,.webp,.pdf"
              onChange={handleFileChange}
              className="hidden"
            />
            {receiptTarget.status !== 'voided' && (isAdmin || !receiptTarget.isLocked) && (
              <div className="flex justify-end">
                <Button
                  size="sm"
                  isLoading={uploadingReceipt}
                  onClick={() => {
                    replaceIdRef.current = undefined;
                    fileInputRef.current?.click();
                  }}
                >
                  <Upload className="h-3.5 w-3.5" />
                  Upload Receipt
                </Button>
              </div>
            )}
            {receiptTarget.isLocked && !isAdmin && (
              <p className="rounded-lg bg-slate-100 p-2.5 text-xs text-slate-600">
                This expense is verified and locked. You can view/download receipts only.
              </p>
            )}
            {loadingReceipts ? (
              <Loader2 className="mx-auto h-5 w-5 animate-spin text-teal-700" />
            ) : receipts.length === 0 ? (
              <p className="py-4 text-center text-xs text-slate-500">No receipts uploaded yet.</p>
            ) : (
              <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200">
                {receipts.map((r) => (
                  <li key={r.id} className="flex items-center justify-between gap-2 px-3.5 py-2.5 text-xs">
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-slate-900">{r.originalFilename}</p>
                      <p className="text-slate-500 tabular-nums">
                        {Math.max(1, Math.round(r.sizeBytes / 1024))} KB ·{' '}
                        {r.isCurrent ? 'Current' : r.removedAt ? 'Removed (history)' : 'Replaced (history)'}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <Button
                        size="sm"
                        variant="ghost"
                        title="Download"
                        onClick={() => void handleDownloadReceipt(receiptTarget.id, r)}
                      >
                        <Download className="h-3.5 w-3.5" />
                      </Button>
                      {r.isCurrent && receiptTarget.status !== 'voided' && (isAdmin || !receiptTarget.isLocked) && (
                        <>
                          <Button
                            size="sm"
                            variant="ghost"
                            title="Replace"
                            onClick={() => {
                              replaceIdRef.current = r.id;
                              fileInputRef.current?.click();
                            }}
                          >
                            Replace
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            title="Remove"
                            className="text-rose-600"
                            onClick={() => void handleRemoveReceipt(receiptTarget.id, r)}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </Modal>

      {/* Return / Void Reason Modal (Admin) */}
      <Modal
        open={Boolean(reasonAction)}
        onClose={() => setReasonAction(null)}
        title={
          reasonAction?.mode === 'void'
            ? `Void ${reasonAction.expense.expenseCode}`
            : `Return ${reasonAction?.expense.expenseCode} for Correction`
        }
        description={
          reasonAction?.mode === 'void'
            ? 'Voided expenses are excluded from totals but preserved permanently in history.'
            : 'Staff will be able to edit and resubmit this expense.'
        }
        maxWidthClass="max-w-md"
      >
        <div className="space-y-3">
          <textarea
            rows={3}
            value={reasonText}
            onChange={(e) => setReasonText(e.target.value)}
            placeholder="Reason (required)..."
            className="w-full rounded-lg border border-slate-300 p-2.5 text-sm focus:border-teal-600 focus:outline-none"
          />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setReasonAction(null)}>Cancel</Button>
            <Button
              variant={reasonAction?.mode === 'void' ? 'danger' : 'primary'}
              isLoading={busyId === reasonAction?.expense.id}
              onClick={() => void handleConfirmReasonAction()}
            >
              Confirm
            </Button>
          </div>
        </div>
      </Modal>

      {/* Audit History Modal */}
      <Modal
        open={Boolean(historyTarget)}
        onClose={() => setHistoryTarget(null)}
        title={`Audit History · ${historyTarget?.expenseCode ?? ''}`}
        maxWidthClass="max-w-md"
      >
        <ol className="space-y-2.5 border-l-2 border-teal-200 pl-4 text-xs">
          {(historyTarget?.events ?? []).map((ev) => (
            <li key={ev.id}>
              <p className="font-semibold text-slate-900">
                <span className="uppercase text-teal-800">{ev.eventType}</span> · {ev.actorName} ({ev.actorRole})
              </p>
              <p className="text-slate-600">{ev.message}</p>
              <p className="text-[11px] text-slate-400 tabular-nums">
                {new Date(ev.createdAt).toLocaleString()}
              </p>
            </li>
          ))}
        </ol>
      </Modal>
    </div>
  );
}
