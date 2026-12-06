import React, { useState, useEffect } from 'react';
import { RATING_COLORS, type ScanHistoryItem } from '../types/api';
import { getScanHistory, downloadAuditReport, isAuthenticated } from '../api/client';
import { MascotHelper } from '../components/MascotIllustration';
import {
  History,
  Search,
  CheckCircle2,
  AlertTriangle,
  ArrowRight,
  Calendar,
  FileDown,
  RefreshCw,
  CheckCircle,
  Wifi,
} from 'lucide-react';

interface HistoryViewProps {
  onSelectProduct?: (productId: string) => void;
}

export const HistoryView: React.FC<HistoryViewProps> = ({ onSelectProduct }) => {
  const [history, setHistory] = useState<ScanHistoryItem[]>([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(() => isAuthenticated());
  const [loadError, setLoadError] = useState<string | null>(() =>
    isAuthenticated() ? null : 'Sign in to view your scan history.'
  );
  const [searchQuery, setSearchQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState<'all' | 'food' | 'cosmetic'>('all');
  const [complianceFilter, setComplianceFilter] = useState<'all' | 'compliant' | 'violating'>('all');
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!isAuthenticated()) {
      return;
    }
    let active = true;
    getScanHistory(page, 20)
      .then((data) => {
        if (active) { setHistory(data.items); setTotal(data.total); }
      })
      .catch((err: unknown) => {
        if (!active) return;
        const axiosErr = err as { code?: string; response?: { status?: number } };
        if (!axiosErr?.response) {
          setLoadError(
            'Could not reach the server. It may be waking up — please wait and refresh the page.'
          );
        } else if (axiosErr?.response?.status === 401) {
          setLoadError('Session expired. Please sign in again.');
        } else {
          setLoadError('Failed to load history. Please try refreshing the page.');
        }
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [page]);

  const filteredHistory = history.filter((item) => {
    const matchesSearch =
      item.productName.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.brand.toLowerCase().includes(searchQuery.toLowerCase());

    const matchesCategory =
      categoryFilter === 'all' || item.category === categoryFilter;

    const matchesCompliance =
      complianceFilter === 'all' ||
      (complianceFilter === 'compliant' && item.isCompliant) ||
      (complianceFilter === 'violating' && !item.isCompliant);

    return matchesSearch && matchesCategory && matchesCompliance;
  });

  const handleRowPdfDownload = async (item: ScanHistoryItem) => {
    setDownloadingId(item.id);
    try {
      // item.id is the scan UUID from the backend
      await downloadAuditReport(item.id);
      setToastMessage(`Downloaded PDF audit report for "${item.productName}".`);
    } catch {
      setToastMessage('Download failed. Please try again.');
    } finally {
      setDownloadingId(null);
      setTimeout(() => setToastMessage(null), 3000);
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8 font-sans">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-[#27AE60]/10 text-[#1E8449] border border-[#27AE60]/20 mb-1.5">
            <History className="w-3.5 h-3.5" />
            <span>Inspection Timeline</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-neutral-900 tracking-tight">
            Scan &amp; Metrology History
          </h1>
          <p className="text-xs sm:text-sm text-neutral-500 mt-1">
            Review and export your previously analyzed consumer packages and statutory compliance reports.
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs font-semibold text-neutral-600 bg-[#F9FAF8] px-3.5 py-2 rounded-xl border border-neutral-200">
          <span>Total Scans Logged:</span>
          <span className="font-bold text-neutral-900 bg-white px-2 py-0.5 rounded-lg border border-neutral-200 shadow-2xs">
            {total}
          </span>
        </div>
      </div>

      {toastMessage && (
        <div className="p-3.5 rounded-xl bg-emerald-50 text-[#1E8449] text-xs font-bold flex items-center gap-2 animate-in fade-in border border-emerald-200 shadow-2xs">
          <CheckCircle className="w-4 h-4 text-[#27AE60]" />
          <span>{toastMessage}</span>
        </div>
      )}

      {/* Loading state */}
      {isLoading && (
        <div className="p-8 text-center bg-white rounded-3xl border border-neutral-200/80 flex flex-col items-center gap-3">
          <RefreshCw className="w-6 h-6 animate-spin text-[#27AE60]" />
          <span className="text-xs font-semibold text-neutral-500">Loading your scan history…</span>
        </div>
      )}

      {/* Error / unauthenticated state */}
      {!isLoading && loadError && (
        <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 text-xs font-medium flex items-start gap-3 animate-in fade-in">
          <Wifi className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />
          <span>{loadError}</span>
        </div>
      )}

      {/* Filter and Search Bar — only shown when data is available */}
      {!isLoading && !loadError && (
      <>
      <div className="p-4 rounded-2xl bg-white border border-neutral-200/80 shadow-xs space-y-3">
        <div className="flex flex-col md:flex-row gap-3">
          {/* Search Input */}
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search by product name, brand (e.g. Amul, Silk)..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-10 pr-4 py-2 text-xs sm:text-sm rounded-xl border border-neutral-200 bg-[#F9FAF8] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60] focus:border-transparent transition-all"
            />
          </div>

          {/* Category Filter Pills */}
          <div className="flex items-center gap-1.5 bg-[#F9FAF8] p-1 rounded-xl border border-neutral-200/80 shrink-0">
            {(['all', 'food', 'cosmetic'] as const).map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setCategoryFilter(cat)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold capitalize transition-all ${
                  categoryFilter === cat
                    ? 'bg-white text-neutral-900 shadow-2xs'
                    : 'text-neutral-500 hover:text-neutral-900'
                }`}
              >
                {cat}
              </button>
            ))}
          </div>

          {/* Compliance Filter Pills */}
          <div className="flex items-center gap-1.5 bg-[#F9FAF8] p-1 rounded-xl border border-neutral-200/80 shrink-0">
            {(['all', 'compliant', 'violating'] as const).map((comp) => (
              <button
                key={comp}
                type="button"
                onClick={() => setComplianceFilter(comp)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold capitalize transition-all ${
                  complianceFilter === comp
                    ? 'bg-white text-neutral-900 shadow-2xs'
                    : 'text-neutral-500 hover:text-neutral-900'
                }`}
              >
                {comp === 'violating' ? 'Non-Compliant' : comp}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* History Items Feed */}
      <div className="space-y-3">
        {filteredHistory.length === 0 ? (
          <div className="p-12 text-center bg-white rounded-3xl border border-neutral-200/80 flex flex-col items-center justify-center">
            <MascotHelper
              message="No scanned products match this filter. Try clearing your search!"
              mood="happy"
              size="md"
            />
          </div>
        ) : (
          filteredHistory.map((item: ScanHistoryItem) => {
            const scoreColor = item.ratingTier ? RATING_COLORS[item.ratingTier] : '#9CA3AF';
            const isDownloading = downloadingId === item.id;

            return (
              <div
                key={item.id}
                className="p-4 sm:p-5 rounded-2xl bg-white border border-neutral-200/80 hover:border-emerald-300 hover:shadow-md transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-4"
              >
                {/* Left: Product Thumbnail & Details */}
                <div className="flex items-center gap-4">
                  {item.thumbnailUrl && (
                    <img
                      src={item.thumbnailUrl}
                      alt={item.productName}
                      className="w-14 h-14 sm:w-16 sm:h-16 object-cover rounded-xl border border-neutral-200 shrink-0"
                    />
                  )}

                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400">
                        {item.brand}
                      </span>
                      <span className="text-neutral-300">•</span>
                      <span className="text-[10px] font-semibold uppercase text-neutral-500">
                        {item.category}
                      </span>
                    </div>

                    <h3 className="text-sm sm:text-base font-bold text-neutral-900 mt-0.5 leading-snug">
                      {item.productName}
                    </h3>

                    <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-500 mt-1">
                      <span className="flex items-center gap-1 text-[11px]">
                        <Calendar className="w-3 h-3 text-neutral-400" />
                        {item.timestamp && !Number.isNaN(Date.parse(item.timestamp))
                          ? new Date(item.timestamp).toLocaleString('en-IN')
                          : item.timestamp}
                      </span>

                      <span>•</span>

                      {item.complianceStatus === 'compliant' ? (
                        <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#1E8449]">
                          <CheckCircle2 className="w-3 h-3 text-[#27AE60]" />
                          Compliant Metrology
                        </span>
                      ) : item.complianceStatus === 'non_compliant' ? (
                        <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#E74C3C]">
                          <AlertTriangle className="w-3 h-3 text-[#E74C3C]" />
                          Metrology Violation
                        </span>
                      ) : <span className="text-[11px] font-semibold text-amber-700">Needs Verification</span>}

                      <span>•</span>

                      <span className="text-[11px] text-neutral-500">
                        {item.flaggedCount === 0
                          ? 'Clean formulation'
                          : `${item.flaggedCount} flagged ingredient${item.flaggedCount > 1 ? 's' : ''}`}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Right: Score Pill & Action Buttons (Download PDF + View Report) */}
                <div className="flex flex-wrap items-center justify-between sm:justify-end gap-2.5 self-end sm:self-center w-full sm:w-auto pt-2 sm:pt-0 border-t sm:border-0 border-neutral-100">
                  <div
                    className="flex flex-col items-center justify-center px-3 py-1.5 rounded-xl border text-white font-black text-xs shadow-2xs"
                    style={{
                      backgroundColor: scoreColor,
                      borderColor: scoreColor,
                    }}
                  >
                    <span>{item.score ?? '—'}</span>
                    <span className="text-[9px] font-medium opacity-90 leading-none">{item.score === null ? 'Insufficient data' : '/ 100'}</span>
                  </div>

                  {/* 'Download PDF' pill button on every history row */}
                  <button
                    type="button"
                    onClick={() => handleRowPdfDownload(item)}
                    disabled={isDownloading}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-bold bg-white text-[#1E8449] border border-emerald-300 hover:bg-emerald-50 transition-colors shadow-2xs disabled:opacity-50"
                    title="Download Statutory PDF Audit Report"
                  >
                    {isDownloading ? (
                      <RefreshCw className="w-3 h-3 animate-spin text-[#27AE60]" />
                    ) : (
                      <FileDown className="w-3.5 h-3.5 text-[#27AE60]" />
                    )}
                    <span>Download PDF</span>
                  </button>

                  {/* View Report Link */}
                  <a
                    href="/"
                    onClick={(e) => {
                      if (onSelectProduct) {
                        e.preventDefault();
                        onSelectProduct(item.productId);
                      }
                    }}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-[#F9FAF8] text-neutral-700 border border-neutral-200 hover:bg-neutral-100 hover:text-neutral-900 transition-colors"
                  >
                    <span>View Report</span>
                    <ArrowRight className="w-3 h-3" />
                  </a>
                </div>
              </div>
            );
          })
        )}
      </div>
      {total > 20 && <div className="flex justify-center gap-3"><button type="button" disabled={page <= 1} onClick={() => setPage((value) => value - 1)} className="rounded-lg border px-3 py-2 text-xs disabled:opacity-40">Previous</button><span className="py-2 text-xs text-neutral-600">Page {page} of {Math.ceil(total / 20)}</span><button type="button" disabled={page >= Math.ceil(total / 20)} onClick={() => setPage((value) => value + 1)} className="rounded-lg border px-3 py-2 text-xs disabled:opacity-40">Next</button></div>}
      </>
      )}
    </div>
  );
};

export default HistoryView;
