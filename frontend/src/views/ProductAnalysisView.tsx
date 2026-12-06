import React, { useState, useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import type { ProductAnalysis, UserProfile } from '../types/api';
import {
  getProductAnalysis,
  analyzePackageImage,
  downloadAuditReport,
  getUserProfile,
  isAuthenticated,
} from '../api/client';
import { ScoreGauge } from '../components/ScoreGauge';
import { LegalMetrologyCard } from '../components/LegalMetrologyCard';
import { FlaggedIngredientsList } from '../components/FlaggedIngredientsList';
import { AlternativeProductsSection } from '../components/AlternativeProductsSection';
import { HeroMascotScene, FeatureShowcaseCards } from '../components/MascotIllustration';
import {
  CheckCircle,
  Tag,
  Share2,
  Bookmark,
  RefreshCw,
  AlertOctagon,
  FileDown,
  ArrowRight,
  Search,
  Sparkles,
  X,
  Utensils,
  Droplets,
  Wifi,
} from 'lucide-react';

// ---------------------------------------------------------------------------
// Search UX constants
// ---------------------------------------------------------------------------

const CATEGORY_FILTERS = [
  { label: 'All', value: 'all' },
  { label: 'Food', value: 'food', icon: Utensils },
  { label: 'Cosmetics', value: 'cosmetic', icon: Droplets },
] as const;

type CategoryFilter = (typeof CATEGORY_FILTERS)[number]['value'];

/** Quick-sample chips shown below the search bar */
const SAMPLE_CHIPS = [
  { label: 'Amul Milk', query: '8901262010058', category: 'food' as const },
  { label: 'Herbal Silk Shampoo', query: '8904005928114', category: 'cosmetic' as const },
  { label: 'Country Delight Milk', query: 'country delight milk', category: 'food' as const },
  { label: 'Parabens', query: 'methylparaben', category: 'cosmetic' as const },
  { label: 'INS 102', query: 'tartrazine ins 102', category: 'food' as const },
];

// ---------------------------------------------------------------------------
// Skeleton loader component
// ---------------------------------------------------------------------------

const SkeletonBlock: React.FC<{ className?: string }> = ({ className = '' }) => (
  <div className={`animate-pulse rounded-xl bg-neutral-100 ${className}`} />
);

const ResultSkeleton: React.FC = () => (
  <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start mt-6">
    <div className="lg:col-span-5 space-y-4">
      <div className="bg-white rounded-3xl border border-neutral-200/80 p-6 space-y-4">
        <SkeletonBlock className="h-48 w-48 mx-auto rounded-2xl" />
        <SkeletonBlock className="h-4 w-24 mx-auto" />
        <SkeletonBlock className="h-6 w-48 mx-auto" />
        <SkeletonBlock className="h-32 w-32 mx-auto rounded-full" />
        <SkeletonBlock className="h-14 w-full" />
      </div>
    </div>
    <div className="lg:col-span-7 space-y-4">
      <SkeletonBlock className="h-40 w-full" />
      <SkeletonBlock className="h-56 w-full" />
      <SkeletonBlock className="h-40 w-full" />
    </div>
  </div>
);

// ---------------------------------------------------------------------------
// Main view
// ---------------------------------------------------------------------------

export const ProductAnalysisView: React.FC = () => {
  // Active product state — null until a search completes
  const [currentProduct, setCurrentProduct] = useState<ProductAnalysis | null>(null);
  const [userProfile, setUserProfile] = useState<UserProfile | null>(null);

  // Search state
  const [searchInput, setSearchInput] = useState('');
  const [categoryFilter, setCategoryFilter] = useState<CategoryFilter>('all');
  const [isSearching, setIsSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [hasSearched, setHasSearched] = useState(false);
  const [notFound, setNotFound] = useState(false);
  const [networkError, setNetworkError] = useState<string | null>(null);
  const [ambiguousCandidates, setAmbiguousCandidates] = useState<NonNullable<ProductAnalysis['candidates']>>([]);
  const [uploadError, setUploadError] = useState<{ reason: string; guidance: string; canRetake: boolean } | null>(null);
  const uploadInputRef = useRef<HTMLInputElement>(null);

  // General interaction state
  const [bookmarked, setBookmarked] = useState(false);
  const [isDownloadingPdf, setIsDownloadingPdf] = useState(false);
  const [statusNotification, setStatusNotification] = useState<string | null>(null);

  const searchInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (isAuthenticated()) {
      getUserProfile()
        .then((profile) => setUserProfile(profile))
        .catch(() => {/* profile is optional; fail silently */});
    }
  }, []);

  // -------------------------------------------------------------------------
  // Helpers
  // -------------------------------------------------------------------------

  const notify = (msg: string, ms = 3000) => {
    setStatusNotification(msg);
    setTimeout(() => setStatusNotification(null), ms);
  };

  /** Display a product without going through the search flow */
  const handleProductSwitch = (product: ProductAnalysis) => {
    setCurrentProduct(product);
    setSearchInput(product.barcode || product.name);
    setNotFound(false);
    setNetworkError(null);
    setHasSearched(true);
    notify(`Loaded inspection report for "${product.name}"`);
  };

  // -------------------------------------------------------------------------
  // Search submission
  // -------------------------------------------------------------------------

  const handleSearch = async (overrideQuery?: string, overrideCategory?: CategoryFilter, candidate?: NonNullable<ProductAnalysis['candidates']>[number]) => {
    const query = (overrideQuery ?? searchInput).trim();
    const cat = overrideCategory ?? categoryFilter;

    if (!query) {
      setSearchError('Enter a product name, brand, barcode, or ingredient to search.');
      searchInputRef.current?.focus();
      return;
    }

    if (!isAuthenticated()) {
      setSearchError('Please sign in to search products.');
      return;
    }

    setSearchError(null);
    setNotFound(false);
    setNetworkError(null);
    setAmbiguousCandidates([]);
    setIsSearching(true);
    setHasSearched(true);

    const apiCategory = cat === 'all' ? 'auto' : cat;

    try {
      const result = await getProductAnalysis(query, apiCategory, candidate);
      if (result.resolutionStatus === 'ambiguous') {
        setCurrentProduct(null);
        setAmbiguousCandidates(result.candidates ?? []);
        return;
      }
      setCurrentProduct(result);
      notify(`Loaded analysis for "${result.name}"`);
    } catch (err: unknown) {
      const axiosErr = err as {
        response?: { status?: number; data?: { detail?: string; code?: string; reason?: string; guidance?: string } };
        code?: string;
      };
      if (axiosErr?.response?.status === 404 && axiosErr?.response?.data?.code === 'not_found') {
        setNotFound(true);
      } else if (axiosErr?.response?.status === 429) {
        setNetworkError('Too many searches. Please wait a minute and try again.');
      } else if (axiosErr?.response?.status === 422 && /^\d+$/.test(query) && !/^\d{8,14}$/.test(query)) {
        setSearchError('Barcode must contain 8 to 14 digits.');
      } else if (axiosErr?.response?.status === 401) {
        setSearchError('Session expired. Please sign in again.');
      } else if (axiosErr?.code === 'ECONNABORTED' || !axiosErr?.response) {
        setNetworkError(
          'The backend is waking up from sleep (Render free tier). ' +
            'This can take up to 45 seconds on the first request. Please wait and try again.'
        );
      } else {
        const detail = axiosErr?.response?.data?.detail;
        setNetworkError(
          detail ?? 'An unexpected error occurred. Please try again.'
        );
      }
    } finally {
      setIsSearching(false);
    }
  };

  const handlePhotoUpload = async (file?: File) => {
    if (!file) return;
    if (!isAuthenticated()) { setUploadError({ reason: 'Sign in to inspect a package photo.', guidance: '', canRetake: false }); return; }
    setIsSearching(true); setUploadError(null); setSearchError(null); setAmbiguousCandidates([]);
    try {
      const result = await analyzePackageImage(file, { category: categoryFilter === 'all' ? 'auto' : categoryFilter });
      if (result.resolutionStatus === 'ambiguous') {
        setCurrentProduct(null);
        setSearchInput([result.brand, result.name].filter(Boolean).join(' '));
        setAmbiguousCandidates(result.candidates ?? []);
        setHasSearched(true);
        return;
      }
      setCurrentProduct(result); setHasSearched(true);
    } catch (err: unknown) {
      const response = (err as { response?: { status?: number; data?: { code?: string; detail?: string; reason?: string; guidance?: string } } }).response;
      if (response?.status === 422 && response.data?.code === 'retake_photo') {
        const reason = response.data.reason ?? response.data.detail ?? 'unreadable';
        setUploadError({ reason, guidance: response.data.guidance ?? 'Retake a clear, well-lit photo with the full label visible.', canRetake: true });
      } else if (response?.status === 429) {
        setUploadError({ reason: 'Too many uploads. Please wait a minute and try again.', guidance: '', canRetake: false });
      } else if (response?.status === 422) {
        setUploadError({ reason: response.data?.detail ?? 'The photo could not be processed.', guidance: '', canRetake: true });
      } else {
        setUploadError({ reason: response?.data?.detail ?? 'Photo upload failed. Please try again.', guidance: '', canRetake: true });
      }
    } finally { setIsSearching(false); }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') handleSearch();
  };

  const handleClearSearch = () => {
    setSearchInput('');
    setSearchError(null);
    setNotFound(false);
    setHasSearched(false);
    searchInputRef.current?.focus();
  };

  // -------------------------------------------------------------------------
  // PDF download
  // -------------------------------------------------------------------------

  const handleDownloadPdf = async () => {
    if (!currentProduct) return;
    setIsDownloadingPdf(true);
    // Use the backend scan UUID when available, fall back to product id
    const reportId =
      (currentProduct as ProductAnalysis & { _scanId?: string })._scanId ??
      currentProduct.id;
    try {
      await downloadAuditReport(reportId, currentProduct);
      notify(`Downloaded statutory audit report for "${currentProduct.name}" (PDF).`);
    } catch {
      notify('PDF download failed. Please try again.');
    } finally {
      setIsDownloadingPdf(false);
    }
  };

  // -------------------------------------------------------------------------
  // Personalized allergen detection
  // -------------------------------------------------------------------------

  const detectPersonalizedAlerts = () => {
    if (!userProfile || !currentProduct) return [];
    const alerts: Array<{ ingredient: string; userPreference: string; reason: string }> = [];
    const userAllergies = userProfile.allergies || [];
    const flagged = currentProduct.flaggedIngredients || [];

    for (const item of flagged) {
      const ingNameLower = item.name.toLowerCase();
      if (
        userAllergies.some((a) => a.toLowerCase().includes('sulfate')) &&
        (ingNameLower.includes('sulfate') || ingNameLower.includes('sles') || ingNameLower.includes('sls'))
      ) {
        alerts.push({
          ingredient: item.name,
          userPreference: 'Sulfates (SLES / SLS)',
          reason: 'Matches your saved hypersensitivity alert for harsh sulfated foaming agents.',
        });
      }
      if (
        userAllergies.some((a) => a.toLowerCase().includes('paraben')) &&
        ingNameLower.includes('paraben')
      ) {
        alerts.push({
          ingredient: item.name,
          userPreference: 'Parabens (Methyl / Propyl)',
          reason: 'Matches your saved endocrine-disruptor avoid list.',
        });
      }
      if (
        userAllergies.some((a) => a.toLowerCase().includes('dye') || a.toLowerCase().includes('19140')) &&
        (ingNameLower.includes('19140') || ingNameLower.includes('tartrazine') || ingNameLower.includes('dye'))
      ) {
        alerts.push({
          ingredient: item.name,
          userPreference: 'Artificial Azo Dyes (CI 19140)',
          reason: 'Matches your registered contact dermatitis trigger.',
        });
      }
      if (
        userProfile.dietaryPreferences.some((d) => d.toLowerCase().includes('lactose')) &&
        ingNameLower.includes('lactose')
      ) {
        alerts.push({
          ingredient: item.name,
          userPreference: 'Lactose-Conscious Dietary Goal',
          reason: 'Contains naturally occurring milk lactose sugars.',
        });
      }
    }
    return alerts;
  };

  const personalAlerts = detectPersonalizedAlerts();

  // -------------------------------------------------------------------------
  // Render
  // -------------------------------------------------------------------------

  return (
    <div className="space-y-10 pb-16 font-sans">
      {/* ------------------------------------------------------------------ */}
      {/* HERO — search-first layout                                           */}
      {/* ------------------------------------------------------------------ */}
      <section className="bg-gradient-to-b from-[#F9FAF8] via-white to-white border-b border-neutral-100/90 pt-10 sm:pt-14 pb-12 px-4 sm:px-6 lg:px-8">
        <div className="max-w-7xl mx-auto">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-12 items-center">
            {/* Left — headline + search bar */}
            <div className="lg:col-span-7 space-y-6 text-left">
              <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-bold bg-[#27AE60]/10 text-[#1E8449] border border-[#27AE60]/20 shadow-2xs">
                <Sparkles className="w-4 h-4 text-[#27AE60]" />
                <span>100% Independent Health &amp; Statutory Analysis</span>
              </div>

              <h1 className="text-3xl sm:text-5xl lg:text-6xl font-black text-neutral-900 tracking-tight leading-[1.12]">
                Make the{' '}
                <span className="font-handwritten text-[#27AE60] text-4xl sm:text-6xl lg:text-7xl block sm:inline">
                  right choices
                </span>{' '}
                for your health &amp; pantry
              </h1>

              <p className="text-sm sm:text-base text-neutral-600 leading-relaxed max-w-xl">
                Search any product by name, brand, barcode&nbsp;/ EAN number, or ingredient&nbsp;/
                INS code. SafeScan decodes nutritional density, hidden toxic chemicals, and checks
                mandatory Indian Legal Metrology declarations with zero commercial advertising.
              </p>

              {/* ── SEARCH BAR ── */}
              <div
                id="search-card"
                className="bg-white rounded-2xl border border-neutral-200/90 p-4 shadow-sm space-y-3 scroll-mt-24"
              >
                {/* Category filter pills */}
                <div className="flex items-center gap-1.5 flex-wrap">
                  {CATEGORY_FILTERS.map((f) => (
                    <button
                      key={f.value}
                      type="button"
                      onClick={() => setCategoryFilter(f.value)}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold transition-all ${
                        categoryFilter === f.value
                          ? 'bg-[#27AE60] text-white shadow-xs'
                          : 'bg-[#F9FAF8] text-neutral-600 border border-neutral-200 hover:border-neutral-300'
                      }`}
                    >
                      {'icon' in f && f.icon ? <f.icon className="w-3.5 h-3.5" /> : null}
                      {f.label}
                    </button>
                  ))}
                </div>

                {/* Input row */}
                <form
                  onSubmit={(e) => { e.preventDefault(); handleSearch(); }}
                  className="flex flex-col sm:flex-row gap-2.5"
                >
                  <div className="relative flex-1">
                    <Search className="w-5 h-5 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      ref={searchInputRef}
                      type="text"
                      value={searchInput}
                      onChange={(e) => {
                        setSearchInput(e.target.value);
                        if (searchError) setSearchError(null);
                        if (notFound) setNotFound(false);
                      }}
                      onKeyDown={handleKeyDown}
                      placeholder="Product name, brand, barcode (EAN-8/13), ingredient, or INS code…"
                      className="w-full pl-11 pr-10 py-3 text-sm rounded-xl border border-neutral-200 bg-[#F9FAF8] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60] focus:border-transparent transition-all"
                      autoComplete="off"
                      spellCheck={false}
                    />
                    {searchInput && (
                      <button
                        type="button"
                        onClick={handleClearSearch}
                        className="absolute right-3 top-1/2 -translate-y-1/2 p-0.5 rounded-full text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
                        aria-label="Clear search"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    )}
                  </div>

                  <button
                    type="submit"
                    disabled={isSearching}
                    className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl text-sm font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-sm transition-all active:scale-[0.98] disabled:opacity-60 shrink-0"
                  >
                    {isSearching ? (
                      <>
                        <RefreshCw className="w-4 h-4 animate-spin" />
                        <span>Searching…</span>
                      </>
                    ) : (
                      <>
                        <Search className="w-4 h-4" />
                        <span>Search</span>
                      </>
                    )}
                  </button>
                </form>

                <div className="flex flex-wrap items-center gap-3 text-xs">
                  <input ref={uploadInputRef} type="file" accept="image/*" className="hidden" onChange={(event) => { const file = event.target.files?.[0]; event.currentTarget.value = ''; void handlePhotoUpload(file); }} />
                  <button type="button" disabled={isSearching} onClick={() => uploadInputRef.current?.click()} className="rounded-xl border border-neutral-200 bg-[#F9FAF8] px-3 py-2 font-semibold text-neutral-700 disabled:opacity-50">Upload label photo</button>
                  {uploadError && <div role="alert" className="flex flex-wrap items-center gap-2 text-rose-800"><span><strong>{uploadError.reason}</strong>{uploadError.guidance && ` — ${uploadError.guidance}`}</span>{uploadError.canRetake && <button type="button" onClick={() => uploadInputRef.current?.click()} className="underline font-bold">Retake photo</button>}</div>}
                </div>

                {/* Validation error */}
                {searchError && (
                  <p className="text-xs text-rose-600 font-medium flex items-center gap-1.5 animate-in fade-in">
                    <AlertOctagon className="w-3.5 h-3.5 shrink-0" />
                    {searchError}
                  </p>
                )}

                {/* Quick-sample chips */}
                <div className="flex flex-wrap items-center gap-2 pt-0.5">
                  <span className="text-[11px] font-semibold text-neutral-400 uppercase tracking-wider">
                    Quick samples:
                  </span>
                  {SAMPLE_CHIPS.map((chip) => (
                    <button
                      key={chip.query}
                      type="button"
                      onClick={() => {
                        setSearchInput(chip.query);
                        setCategoryFilter(chip.category);
                        handleSearch(chip.query, chip.category);
                      }}
                      className={`px-2.5 py-1 rounded-xl text-[11px] font-bold border transition-all hover:shadow-xs ${
                        chip.category === 'food'
                          ? 'bg-white text-neutral-700 border-neutral-200 hover:border-emerald-300 hover:text-[#1E8449]'
                          : 'bg-white text-neutral-700 border-neutral-200 hover:border-rose-300 hover:text-[#E74C3C]'
                      }`}
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {/* Right — mascot scene */}
            <div className="lg:col-span-5 flex justify-center">
              <HeroMascotScene
                activeProduct={currentProduct ?? undefined}
                onToggleProduct={undefined}
              />
            </div>
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------------------ */}
      {/* STATUS TOAST                                                         */}
      {/* ------------------------------------------------------------------ */}
      {statusNotification && (
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="p-3.5 rounded-xl bg-emerald-50 text-[#1E8449] text-xs font-bold flex items-center gap-2 animate-in fade-in border border-emerald-200 shadow-2xs">
            <CheckCircle className="w-4 h-4 text-[#27AE60]" />
            <span>{statusNotification}</span>
          </div>
        </div>
      )}

      {/* ------------------------------------------------------------------ */}
      {/* NETWORK / COLD-START ERROR                                           */}
      {/* ------------------------------------------------------------------ */}
      {!isSearching && networkError && (
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 text-xs font-medium flex items-start gap-3 animate-in fade-in shadow-2xs">
            <Wifi className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />
            <div>
              <span className="font-bold block mb-0.5">Server notice</span>
              {networkError}
            </div>
          </div>
        </div>
      )}

      {!isSearching && ambiguousCandidates.length > 0 && <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 rounded-2xl border border-amber-200 bg-amber-50 p-5"><h2 className="font-bold text-amber-950">Did you mean?</h2><div className="mt-3 grid gap-2">{ambiguousCandidates.map((candidate, index) => <button key={`${candidate.name}-${index}`} type="button" onClick={() => handleSearch(searchInput, categoryFilter, candidate)} className="rounded-xl border border-amber-200 bg-white p-3 text-left text-sm hover:border-emerald-400"><strong>{candidate.name}</strong>{[candidate.brand, candidate.variant, candidate.size].filter(Boolean).join(' · ') && <span className="ml-2 text-neutral-600">{[candidate.brand, candidate.variant, candidate.size].filter(Boolean).join(' · ')}</span>}</button>)}</div></section>}

      {/* ------------------------------------------------------------------ */}
      {/* SEARCHING SKELETON                                                   */}
      {/* ------------------------------------------------------------------ */}
      {isSearching && (
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="bg-white rounded-3xl border border-neutral-200/80 p-6 shadow-xs">
            <p className="text-xs font-bold text-[#1E8449] flex items-center gap-2 mb-4">
              <RefreshCw className="w-4 h-4 animate-spin text-[#27AE60]" />
              Searching the SafeScan database…
            </p>
            <ResultSkeleton />
          </div>
        </div>
      )}

      {/* ------------------------------------------------------------------ */}
      {/* NOT-FOUND EMPTY STATE                                                */}
      {/* ------------------------------------------------------------------ */}
      {!isSearching && notFound && (
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="bg-white rounded-3xl border border-neutral-200/80 p-10 shadow-xs flex flex-col items-center text-center space-y-4">
            <div className="w-16 h-16 rounded-2xl bg-neutral-100 flex items-center justify-center">
              <Search className="w-8 h-8 text-neutral-400" />
            </div>
            <div>
              <h3 className="text-base font-bold text-neutral-900">No results found</h3>
              <p className="text-xs text-neutral-500 mt-1 max-w-xs">
                We couldn't find a match for "{searchInput}". Try a barcode number,
                a different spelling, or one of the quick-sample chips above.
              </p>
            </div>
            <div className="flex flex-wrap gap-2 justify-center pt-1">
              {SAMPLE_CHIPS.slice(0, 3).map((chip) => (
                <button
                  key={chip.query}
                  type="button"
                  onClick={() => {
                    setSearchInput(chip.query);
                    setCategoryFilter(chip.category);
                    handleSearch(chip.query, chip.category);
                  }}
                  className="px-3 py-1.5 rounded-xl text-xs font-bold bg-[#F9FAF8] text-neutral-700 border border-neutral-200 hover:border-emerald-300 transition-all"
                >
                  {chip.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ------------------------------------------------------------------ */}
      {/* MAIN INSPECTION RESULT                                               */}
      {/* ------------------------------------------------------------------ */}
      {!isSearching && !notFound && !networkError && currentProduct && (
        <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
          {(currentProduct.isUnverifiedWebResult || Object.values(currentProduct.fieldSources ?? {}).some((source) => ['web_search', 'off'].includes(source.toLowerCase()))) && <div className="rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"><strong>Unverified, from web sources</strong>{currentProduct.listedPrice && <p className="mt-1">Listed price (unverified): {currentProduct.listedPrice}</p>}{(currentProduct.sources ?? []).length > 0 && <div className="mt-2">Sources: {(currentProduct.sources ?? []).map((url) => <a key={url} href={url} target="_blank" rel="noopener noreferrer" className="mr-3 underline">{(() => { try { return new URL(url).hostname; } catch { return url; } })()}</a>)}</div>}</div>}
          {/* Personalized allergen alert banner */}
          {personalAlerts.length > 0 && (
            <div className="rounded-2xl bg-rose-50 border-2 border-rose-300 p-4 sm:p-5 text-rose-950 shadow-xs animate-in slide-in-from-top-2 duration-300">
              <div className="flex items-start gap-3">
                <div className="w-9 h-9 rounded-xl bg-rose-600 text-white flex items-center justify-center shrink-0 shadow-xs">
                  <AlertOctagon className="w-5 h-5" />
                </div>
                <div className="flex-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-sm sm:text-base font-extrabold text-rose-900 tracking-tight">
                      ⚠️ Personalized Health Allergen Alert Detected
                    </h3>
                    <span className="text-[11px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-rose-200/80 text-rose-800">
                      Profile: {userProfile?.skinType || 'Sensitive'}
                    </span>
                  </div>
                  <p className="text-xs text-rose-800 mt-1 leading-relaxed">
                    This product contains ingredients that conflict with your saved household
                    allergies or skin profile:
                  </p>
                  <div className="mt-3 space-y-1.5">
                    {personalAlerts.map((alert, i) => (
                      <div
                        key={i}
                        className="p-2.5 rounded-xl bg-white/90 border border-rose-200 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-xs"
                      >
                        <span className="font-bold text-rose-900">{alert.ingredient}</span>
                        <span className="text-rose-700 font-medium">
                          Triggered by:{' '}
                          <span className="underline font-semibold">{alert.userPreference}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                  <div className="mt-3 flex items-center justify-between text-xs pt-1">
                    <span className="text-rose-700 font-semibold">
                      Recommendation: Consider the verified sulfate/paraben-free alternatives below.
                    </span>
                    <Link
                      to="/profile"
                      className="text-rose-900 font-bold hover:underline inline-flex items-center gap-1"
                    >
                      Update Allergens <ArrowRight className="w-3 h-3" />
                    </Link>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Report header bar */}
          {(currentProduct.enrichmentStatus === 'applied' || currentProduct.extractionPath === 'tesseract_fallback' || (currentProduct.missingPanelsHint?.length ?? 0) > 0) && (
            <aside className="space-y-2 border-l-2 border-emerald-700 pl-4 text-sm text-neutral-800" aria-label="Scan data notes">
              {currentProduct.enrichmentStatus === 'applied' && (
                <p>Some product details were filled from web sources and are unverified.</p>
              )}
              {currentProduct.enrichmentNote && <p>{currentProduct.enrichmentNote}</p>}
              {currentProduct.enrichmentCandidates?.map((candidate, index) => (
                <p key={`${candidate.product_name ?? 'candidate'}-${index}`}>
                  Possible match: {candidate.brand} {candidate.product_name} {candidate.variant} {candidate.net_quantity}
                </p>
              ))}
              {currentProduct.isUnverifiedWebData && (
                <span className="inline-flex rounded-sm border border-amber-500 px-2 py-0.5 text-xs font-semibold text-amber-900">From web, unverified</span>
              )}
              {Object.entries(currentProduct.fieldSources ?? {}).filter(([, source]) => source === 'web_search').map(([field]) => (
                <span key={field} className="ml-2 inline-flex rounded-sm border border-amber-500 px-2 py-0.5 text-xs font-semibold text-amber-900">{field.replaceAll('_', ' ')} · from web, unverified</span>
              ))}
              {currentProduct.enrichmentSources?.length ? (
                <p>Sources: {currentProduct.enrichmentSources.map((url) => <a key={url} className="mr-2 underline" href={url} target="_blank" rel="noreferrer">{new URL(url).hostname}</a>)}</p>
              ) : null}
              {currentProduct.extractionPath === 'tesseract_fallback' && (
                <p>{currentProduct.extractionNote ?? 'Text was read with Tesseract and may be incomplete.'}</p>
              )}
              {currentProduct.missingPanelsHint?.length ? (
                <p>Scan the back panel for ingredients and legal details.</p>
              ) : null}
            </aside>
          )}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-white p-4 sm:p-5 rounded-2xl border border-neutral-200/80 shadow-xs">
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-neutral-400">
                {hasSearched ? 'Search Result:' : 'Sample Report:'}
              </span>
              <span className="text-sm font-bold text-neutral-900">
                {currentProduct?.name}
              </span>
            </div>

            <div className="flex items-center gap-2">
              {/* Download PDF */}
              <button
                type="button"
                onClick={handleDownloadPdf}
                disabled={isDownloadingPdf}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold bg-[#1E8449] hover:bg-[#145a32] text-white shadow-xs transition-all active:scale-[0.98] disabled:opacity-60"
              >
                {isDownloadingPdf ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>Generating PDF…</span>
                  </>
                ) : (
                  <>
                    <FileDown className="w-3.5 h-3.5" />
                    <span>Download PDF Audit Report</span>
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => setBookmarked(!bookmarked)}
                className={`p-2 rounded-xl border transition-colors ${
                  bookmarked
                    ? 'bg-emerald-50 border-emerald-200 text-[#1E8449]'
                    : 'border-neutral-200 text-neutral-400 hover:text-neutral-700'
                }`}
                title="Bookmark"
              >
                <Bookmark className="w-4 h-4" />
              </button>

              <button
                type="button"
                onClick={() => {
                  navigator.clipboard?.writeText(window.location.href);
                  notify('Copied inspection report link to clipboard.', 2500);
                }}
                className="p-2 rounded-xl border border-neutral-200 text-neutral-400 hover:text-neutral-700 transition-colors"
                title="Share Report"
              >
                <Share2 className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Two-column result grid */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
            {/* Left — visuals & score */}
            <div className="lg:col-span-5 space-y-6">
              <div className="bg-white rounded-3xl border border-neutral-200/80 p-6 shadow-xs flex flex-col items-center text-center relative overflow-hidden">
                <div className="w-full flex items-center justify-between mb-4">
                  <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider bg-neutral-100 text-neutral-600">
                    <Tag className="w-3 h-3" />
                    {currentProduct.category}
                  </span>
                  <span className="text-[11px] font-mono text-neutral-400">
                    EAN: {currentProduct.barcode || 'N/A'}
                  </span>
                </div>

                <div className="relative mb-5">
                  <div className="w-48 h-48 sm:w-56 sm:h-56 rounded-2xl overflow-hidden bg-[#F9FAF8] border border-neutral-200/80 p-2 shadow-inner flex items-center justify-center">
                    {currentProduct.imageUrl ? (
                      <img
                        src={currentProduct.imageUrl}
                        alt={currentProduct.name}
                        className="w-full h-full object-cover rounded-xl transition-transform duration-300 hover:scale-105"
                      />
                    ) : (
                      <Search className="w-12 h-12 text-neutral-300" />
                    )}
                  </div>
                </div>

                <span className="text-xs font-bold uppercase tracking-widest text-[#27AE60]">
                  {currentProduct.brand}
                </span>
                <h2 className="text-xl sm:text-2xl font-black text-neutral-900 tracking-tight mt-1 leading-snug">
                  {currentProduct.name}
                </h2>

                <div className="mt-6 pt-6 border-t border-neutral-100 w-full flex flex-col items-center">
                  <ScoreGauge
                    score={currentProduct.score}
                    tier={currentProduct.ratingTier}
                    label={currentProduct.ratingLabel}
                    nutriScore={currentProduct.nutriScore}
                    size="lg"
                  />
                  {(currentProduct.scoreStatus ?? (currentProduct.score === null ? 'insufficient_data' : 'ok')) === 'insufficient_data' && <div className="mt-3 w-full rounded-xl bg-amber-50 p-3 text-left text-xs text-amber-950"><strong>Insufficient data</strong><p>{currentProduct.scoreReason ?? 'Required information is not available.'}</p>{(currentProduct.missingScoreFields ?? []).length > 0 && <p className="mt-1">Missing: {(currentProduct.missingScoreFields ?? []).join(', ')}</p>}</div>}
                  <div className="mt-3 w-full text-left text-xs text-neutral-600"><p>Status: {currentProduct.scoreStatus ?? 'insufficient_data'} · Confidence: {currentProduct.scoreConfidence ?? 'not available'} · Source: {currentProduct.scoreSource === 'web_enriched' ? 'Based on web-sourced data' : currentProduct.scoreSource ?? 'not available'}</p>{(currentProduct.scoreAssumptions ?? []).map((item) => <p key={item}>Assumption: {item}</p>)}{(currentProduct.scoreFactors ?? []).map((factor, index) => <p key={`${factor.factor}-${index}`}>{factor.factor} ({factor.impact}): {factor.detail}{factor.points != null && ` · ${factor.points} points`}{factor.source && ` · ${factor.source}`}</p>)}</div>
                </div>

                <p className="mt-4 text-xs text-neutral-600 leading-relaxed bg-[#F9FAF8] p-3.5 rounded-2xl border border-neutral-200/60 text-left">
                  {currentProduct.summary}
                </p>
              </div>

              {/* Packaging info box */}
              <div className="p-4 rounded-2xl bg-[#F9FAF8] border border-neutral-200/80 text-xs space-y-2">
                <div className="flex items-center justify-between text-neutral-600">
                  <span className="font-semibold">Statutory Standard:</span>
                  <span className="font-mono text-neutral-800">
                    {currentProduct.category === 'food'
                      ? 'FSSAI Standards 2011'
                      : 'BIS IS 7884 / Drugs & Cosmetics'}
                  </span>
                </div>
                <div className="flex items-center justify-between text-neutral-600">
                  <span className="font-semibold">Analyzed At:</span>
                  <span>
                    {currentProduct.scannedAt && !Number.isNaN(Date.parse(currentProduct.scannedAt))
                      ? new Date(currentProduct.scannedAt).toLocaleString('en-IN')
                      : 'Just now'}
                  </span>
                </div>
                <div className="flex items-center justify-between text-neutral-600">
                  <span className="font-semibold">Data Confidence:</span>
                  <span className="font-bold text-neutral-700">{currentProduct.scoreConfidence ?? 'Not available'}</span>
                </div>
              </div>
            </div>

            {/* Right — compliance + ingredients + alternatives */}
            <div className="lg:col-span-7 space-y-8">
              <section>
                <LegalMetrologyCard
                  legalMetrology={currentProduct.legalMetrology}
                  category={currentProduct.category}
                />
              </section>

              <section className="bg-white rounded-3xl border border-neutral-200/80 p-6 shadow-xs">
                <FlaggedIngredientsList
                  ingredients={currentProduct.flaggedIngredients}
                  positivePoints={currentProduct.positivePoints}
                  negativePoints={currentProduct.negativePoints}
                  score={currentProduct.score}
                  category={currentProduct.category}
                  isCompliant={currentProduct.legalMetrology.compliant}
                />
                {currentProduct.ingredientsText && (
                  <div className="mt-6 pt-4 border-t border-neutral-200/60">
                    <span className="text-[11px] font-bold uppercase tracking-wider text-neutral-400 block mb-1">
                      Full Declared Ingredient Statement:
                    </span>
                    <p className="text-xs text-neutral-600 leading-relaxed bg-[#F9FAF8] p-3 rounded-xl border border-neutral-200/60 font-mono">
                      {currentProduct.ingredientsText}
                    </p>
                    {currentProduct.fieldSources?.ingredients_text && <span className="mt-1 inline-block text-[10px] font-semibold text-amber-700">from {currentProduct.fieldSources.ingredients_text}</span>}
                  </div>
                )}
              </section>

              <section className="bg-white rounded-3xl border border-neutral-200/80 p-6 shadow-xs">
                <AlternativeProductsSection
                  alternatives={currentProduct.alternatives}
                  category={currentProduct.category}
                  status={currentProduct.alternativesStatus}
                  reason={currentProduct.alternativesReason}
                />
              </section>
            </div>
          </div>
        </main>
      )}

      {/* ------------------------------------------------------------------ */}
      {/* EDITORIAL FEATURE CARDS                                             */}
      {/* ------------------------------------------------------------------ */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-4">
        <FeatureShowcaseCards
          onSelectProduct={(product) => {
            const targetQuery = product.barcode || product.name;
            setSearchInput(targetQuery);
            setCategoryFilter(product.category);
            if (isAuthenticated()) {
              void handleSearch(targetQuery, product.category);
            } else {
              handleProductSwitch(product);
            }
          }}
        />
      </section>
    </div>
  );
};

export default ProductAnalysisView;
