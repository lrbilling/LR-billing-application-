import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  Eye,
  EyeOff,
  Hotel,
  Lock,
  ShieldCheck,
  UserCheck,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { env } from '../config/env';
import type { UserRole } from '../types';
import { formatDateDDMMYYYY, getTodayISO } from '../utils/dates';
import { Button } from '../components/ui/Button';
import { Input } from '../components/ui/Input';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { Badge } from '../components/ui/Badge';

const LOGIN_SECTIONS = [
  {
    key: 'staff' as UserRole,
    title: 'Staff Login',
    roleLabel: 'Staff',
    defaultUsername: 'staff',
    demoPassword: 'password123',
    description: 'Front-desk access — bookings, check-in/out, rooms, bills, and expenses.',
    icon: UserCheck,
    tone: 'blue' as const,
  },
  {
    key: 'admin' as UserRole,
    title: 'Admin Login',
    roleLabel: 'Admin',
    defaultUsername: 'admin',
    demoPassword: 'password123',
    description: 'Full access — room prices, approvals, auditor reports, and expense verification.',
    icon: ShieldCheck,
    tone: 'teal' as const,
  },
];

export function LoginPage() {
  const { user, login } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();
  const location = useLocation();

  const isLocalTesting = env.useMockApi || import.meta.env.DEV;
  const [selectedRole, setSelectedRole] = useState<UserRole>('staff');
  const [username, setUsername] = useState('staff');
  const [password, setPassword] = useState(isLocalTesting ? 'password123' : '');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const redirectTo =
    (location.state as { from?: { pathname?: string } } | null)?.from?.pathname || '/dashboard';

  if (user) {
    return <Navigate to={redirectTo} replace />;
  }

  const activeSection =
    LOGIN_SECTIONS.find((s) => s.key === selectedRole) ?? LOGIN_SECTIONS[0];

  const handleSelectRole = (section: (typeof LOGIN_SECTIONS)[number]) => {
    setSelectedRole(section.key);
    setUsername(section.defaultUsername);
    setPassword(isLocalTesting ? section.demoPassword : '');
    setShowPassword(false);
    setError(null);
  };

  const performLogin = async (targetUsername: string, targetPassword: string) => {
    setError(null);
    if (!targetUsername.trim() || !targetPassword) {
      setError('Please enter both username and password.');
      return;
    }

    setSubmitting(true);
    try {
      const signedIn = await login({ username: targetUsername, password: targetPassword });
      showToast(
        `Welcome back, ${signedIn.name} (${signedIn.role === 'admin' ? 'Admin' : 'Staff'}).`,
        'success',
      );
      navigate(redirectTo, { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to sign in. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void performLogin(username, password);
  };

  const ActiveIcon = activeSection.icon;

  return (
    <div className="min-h-screen bg-slate-100 lg:grid lg:grid-cols-12">
      {/* Left branding panel (desktop) */}
      <div className="relative hidden overflow-hidden bg-gradient-to-br from-teal-900 via-teal-800 to-slate-900 p-10 text-white lg:col-span-5 lg:flex lg:flex-col lg:justify-between xl:p-14">
        <div className="pointer-events-none absolute -top-24 -right-24 h-72 w-72 rounded-full bg-teal-500/20 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-24 -left-24 h-72 w-72 rounded-full bg-emerald-400/10 blur-3xl" />

        <div className="relative z-10 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-white/15 ring-1 ring-white/25 backdrop-blur">
            <Hotel className="h-6 w-6 text-teal-100" />
          </div>
          <div>
            <p className="text-lg font-bold tracking-tight">Atithi Desk</p>
            <p className="text-xs text-teal-200/90">Hotel Front-Desk Billing</p>
          </div>
        </div>

        <div className="relative z-10 my-12 space-y-6">
          <h1 className="text-3xl leading-tight font-bold tracking-tight xl:text-4xl">
            Simple, fast billing for your front desk.
          </h1>
          <p className="max-w-md text-sm leading-relaxed text-teal-100/85">
            Manage room availability, bookings, check-ins, GST invoices, and Excel reports from
            one calm workspace designed for desktop and tablet.
          </p>

          <ul className="space-y-3 pt-2 text-sm text-teal-50">
            {[
              'Prevents overlapping bookings automatically',
              'Instant bill updates when stay dates change',
              'INR pricing & DD/MM/YYYY date formatting',
              'Privacy-first: ID checked checkbox only, no scans',
            ].map((item) => (
              <li key={item} className="flex items-start gap-2.5">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-teal-300" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="relative z-10 flex items-center justify-between border-t border-white/15 pt-5 text-xs text-teal-200/80">
          <span>Date: {formatDateDDMMYYYY(getTodayISO())}</span>
          <span>{env.useMockApi ? 'Demo / Mock Data Mode' : 'Connected Mode'}</span>
        </div>
      </div>

      {/* Right login area */}
      <div className="flex min-h-screen items-center justify-center p-4 sm:p-8 lg:col-span-7">
        <div className="w-full max-w-lg">
          {/* Compact header on tablet / mobile */}
          <div className="mb-6 flex items-center justify-center gap-3 lg:hidden">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-700 text-white shadow-xs">
              <Hotel className="h-5 w-5" />
            </div>
            <div>
              <p className="text-lg font-bold text-slate-900">Atithi Desk</p>
              <p className="text-xs text-slate-500">Hotel Front-Desk Billing</p>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
            <div className="mb-5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-xl font-bold text-slate-900">Sign in</h2>
                {env.useMockApi && <Badge tone="amber">Mock Login</Badge>}
              </div>
              <p className="mt-1 text-sm text-slate-500">
                Choose Staff or Admin login below to start your session.
              </p>
            </div>

            {/* Two separate login cards: Staff and Admin */}
            <div className="mb-6 grid grid-cols-1 gap-3 sm:grid-cols-2" role="tablist" aria-label="Login type">
              {LOGIN_SECTIONS.map((section) => {
                const Icon = section.icon;
                const isSelected = selectedRole === section.key;
                const activeStyles =
                  section.key === 'admin'
                    ? 'border-teal-600 bg-teal-50/70 ring-1 ring-teal-600'
                    : 'border-blue-600 bg-blue-50/70 ring-1 ring-blue-600';
                const iconColor = section.key === 'admin' ? 'text-teal-700' : 'text-blue-700';

                return (
                  <button
                    key={section.key}
                    type="button"
                    role="tab"
                    aria-selected={isSelected}
                    onClick={() => handleSelectRole(section)}
                    className={`flex cursor-pointer flex-col items-start rounded-xl border p-3.5 text-left transition ${
                      isSelected
                        ? activeStyles
                        : 'border-slate-200 bg-slate-50/60 hover:border-slate-300 hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                        <Icon className={`h-4 w-4 ${iconColor}`} />
                        {section.title}
                      </span>
                      <Badge tone={section.tone}>{section.roleLabel}</Badge>
                    </div>
                    <p className="mt-1.5 text-xs leading-snug text-slate-600">
                      {section.description}
                    </p>
                  </button>
                );
              })}
            </div>

            {/* Selected role login form section */}
            <div className="rounded-xl border border-slate-200 bg-slate-50/40 p-4 sm:p-5">
              <div className="mb-4 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <ActiveIcon
                    className={`h-4 w-4 ${
                      selectedRole === 'admin' ? 'text-teal-700' : 'text-blue-700'
                    }`}
                  />
                  <h3 className="text-sm font-bold text-slate-900">{activeSection.title}</h3>
                </div>
                <Badge tone={activeSection.tone}>{activeSection.roleLabel}</Badge>
              </div>

              {error && <ErrorBanner message={error} className="mb-4" />}

              <form onSubmit={handleSubmit} className="space-y-4" noValidate>
                <Input
                  label="Username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  placeholder={`e.g. ${activeSection.defaultUsername}`}
                  value={username}
                  onChange={(e) => {
                    setUsername(e.target.value);
                    if (error) setError(null);
                  }}
                  required
                />

                <div className="relative">
                  <Input
                    label="Password"
                    name="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    placeholder="Enter password"
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (error) setError(null);
                    }}
                    className="pr-10"
                    required
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    className="absolute top-[34px] right-2.5 inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-md text-slate-500 hover:bg-slate-100 hover:text-slate-700"
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>

                <Button
                  type="submit"
                  size="lg"
                  isLoading={submitting}
                  className="w-full"
                >
                  <Lock className="h-4 w-4" />
                  Sign in as {activeSection.roleLabel}
                </Button>
              </form>
            </div>

            {isLocalTesting && (
              <p className="mt-5 rounded-lg bg-slate-50 px-3 py-2 text-center text-xs text-slate-500 ring-1 ring-slate-200/70">
                Test credentials: <code className="font-semibold text-slate-700">staff</code> or{' '}
                <code className="font-semibold text-slate-700">admin</code> · Password:{' '}
                <code className="font-semibold text-slate-700">password123</code>
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
