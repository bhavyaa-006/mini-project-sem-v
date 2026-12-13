import React, { useState, useRef, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import type { ProductAnalysis, ProductCategory, UserProfile } from '../types/api';
import { mockFoodProduct, mockCosmeticProduct, mockUserProfile } from '../mockData';
import {
  getProductAnalysis,
  analyzePackageImage,
  downloadAuditReport,
  getUserProfile,
  saveScanToHistory,
  getScanStats,
  getCachedProductById,
  type ScanDashboardStats,
} from '../api/client';
import {
  searchPopularProducts,
  searchProductsByName,
  fetchServerlessProductFallback,
} from '../services/productLookup';
import {
  analyzeProductSafety,
  detectAllergenAndDietaryBadges,
} from '../services/safetyAnalyzer';
import { getStrictCategoryAlternatives } from '../services/alternativesEngine';
import {
  parseLabelOcrText,
  buildProductAnalysisFromOcr,
} from '../services/labelOcr';
import { analyzeTextWithAiFallback } from '../services/aiService';
import { ScoreGauge } from '../components/ScoreGauge';
import { LegalMetrologyCard } from '../components/LegalMetrologyCard';
import { FlaggedIngredientsList } from '../components/FlaggedIngredientsList';
import { AlternativeProductsSection } from '../components/AlternativeProductsSection';
import { HeroMascotScene, FeatureShowcaseCards } from '../components/MascotIllustration';
import { CameraBarcodeScannerModal } from '../components/CameraBarcodeScannerModal';
import {
  Barcode,
  Camera,
  UploadCloud,
  CheckCircle,
  Tag,
  Share2,
  Bookmark,
  RefreshCw,
  AlertOctagon,
  FileDown,
  ArrowRight,
  Image as ImageIcon,
  Search,
  Sparkles,
  ExternalLink,
  ClipboardList,
  X,
  FileText,
  Edit3,
  Copy,
  Check,
  Wand2,
} from 'lucide-react';

export const ProductAnalysisView: React.FC = () => {
  const [searchParams] = useSearchParams();

  // Active product & dashboard stats state
  const [currentProduct, setCurrentProduct] = useState<ProductAnalysis>(() => {
    const pid = searchParams.get('productId');
    return (pid ? getCachedProductById(pid) : null) || mockFoodProduct;
  });
  const [activeTab, setActiveTab] = useState<'barcode' | 'ocr'>('barcode');
  const [userProfile, setUserProfile] = useState<UserProfile>(mockUserProfile);
  const [scanStats, setScanStats] = useState<ScanDashboardStats>(() => getScanStats());

  // Manual Barcode / Product Name Entry state
  const [barcodeInput, setBarcodeInput] = useState('');
  const [barcodeError, setBarcodeError] = useState<string | null>(null);
  const [isCheckingBarcode, setIsCheckingBarcode] = useState(false);

  // Name Search & Zero-Match Paste Fallback state
  const [nameSearchResults, setNameSearchResults] = useState<ProductAnalysis[]>([]);
  const [hasSearchedName, setHasSearchedName] = useState(false);
  const [lastNameQuery, setLastNameQuery] = useState('');
  const [showPasteForm, setShowPasteForm] = useState(false);
  const [pasteProductName, setPasteProductName] = useState('');
  const [pasteCategory, setPasteCategory] = useState<ProductCategory>('food');
  const [pasteIngredientsText, setPasteIngredientsText] = useState('');
  const [pasteError, setPasteError] = useState<string | null>(null);
  const [isAnalyzingPaste, setIsAnalyzingPaste] = useState(false);

  // Live Autocomplete & Camera Scanner state
  const [autocompleteResults, setAutocompleteResults] = useState<ProductAnalysis[]>([]);
  const [isAutocompleteOpen, setIsAutocompleteOpen] = useState(false);
  const [isAutocompleteLoading, setIsAutocompleteLoading] = useState(false);
  const [isCameraModalOpen, setIsCameraModalOpen] = useState(false);
  const searchBoxRef = useRef<HTMLDivElement>(null);
  const autocompleteTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const autocompleteReqIdRef = useRef<number>(0);

  // OCR Upload & Label Extraction Editing state
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [ocrProgressPct, setOcrProgressPct] = useState<number>(0);
  const [ocrProgressText, setOcrProgressText] = useState<string>('Initializing OCR...');
  const [isAnalyzingOcr, setIsAnalyzingOcr] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [ocrError, setOcrError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [isEditingOcrText, setIsEditingOcrText] = useState(false);
  const [editableOcrName, setEditableOcrName] = useState('');
  const [editableOcrText, setEditableOcrText] = useState('');
  const [unclearOcrDraft, setUnclearOcrDraft] = useState<{ productId: string; text: string } | null>(null);
  const [isReanalyzingUnclear, setIsReanalyzingUnclear] = useState(false);

  // General interaction, Deep AI Audit & Inline Ingredient Edit state
  const [bookmarked, setBookmarked] = useState(false);
  const [isDownloadingPdf, setIsDownloadingPdf] = useState(false);
  const [isRunningDeepAi, setIsRunningDeepAi] = useState(false);
  const [copiedSummary, setCopiedSummary] = useState(false);
  const [isEditingIngredientsInline, setIsEditingIngredientsInline] = useState(false);
  const [inlineIngredientsDraft, setInlineIngredientsDraft] = useState('');
  const [inlineCategoryDraft, setInlineCategoryDraft] = useState<ProductCategory>('food');
  const [isSavingInlineIngredients, setIsSavingInlineIngredients] = useState(false);
  const [statusNotification, setStatusNotification] = useState<string | null>(null);

  useEffect(() => {
    getUserProfile().then((profile) => {
      if (profile) setUserProfile(profile);
    });
  }, []);

  // Reconcile scan statistics whenever history updates
  useEffect(() => {
    const syncStats = () => setScanStats(getScanStats());
    syncStats();
    window.addEventListener('safescan-history-updated', syncStats);
    return () => window.removeEventListener('safescan-history-updated', syncStats);
  }, []);

  // Open specific product if navigated via ?productId=...
  useEffect(() => {
    const pid = searchParams.get('productId');
    if (!pid || getCachedProductById(pid)) return;

    getProductAnalysis(pid)
      .then((found) => setCurrentProduct(found))
      .catch(() => {
        // Keep default view if unmatched
      });
  }, [searchParams]);

  // Close autocomplete dropdown when clicking outside & clean up timers on unmount
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (
        searchBoxRef.current &&
        !searchBoxRef.current.contains(event.target as Node)
      ) {
        setIsAutocompleteOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      if (autocompleteTimerRef.current) {
        clearTimeout(autocompleteTimerRef.current);
      }
    };
  }, []);

  const closeAutocomplete = () => {
    if (autocompleteTimerRef.current) {
      clearTimeout(autocompleteTimerRef.current);
      autocompleteTimerRef.current = null;
    }
    autocompleteReqIdRef.current += 1;
    setIsAutocompleteOpen(false);
    setIsAutocompleteLoading(false);
  };

  // Live Autocomplete handler (0ms local popularProducts + 300ms debounced Open Facts API)
  const handleSearchInputChange = (value: string) => {
    setBarcodeInput(value);
    if (barcodeError) setBarcodeError(null);

    if (autocompleteTimerRef.current) {
      clearTimeout(autocompleteTimerRef.current);
      autocompleteTimerRef.current = null;
    }
    autocompleteReqIdRef.current += 1;
    const reqId = autocompleteReqIdRef.current;

    const trimmed = value.trim();
    if (trimmed.length < 2 || /^\d+$/.test(trimmed)) {
      setAutocompleteResults([]);
      setIsAutocompleteOpen(false);
      setIsAutocompleteLoading(false);
      return;
    }

    // Immediate 0ms local catalog matches
    const localMatches = searchPopularProducts(trimmed).slice(0, 6);
    setAutocompleteResults(localMatches);
    setIsAutocompleteOpen(true);
    setIsAutocompleteLoading(true);

    // 300ms debounced live Open Food Facts + Open Beauty Facts search
    autocompleteTimerRef.current = setTimeout(async () => {
      try {
        const remoteMatches = await searchProductsByName(trimmed);
        if (reqId !== autocompleteReqIdRef.current) return;

        const seen = new Set<string>();
        const merged: ProductAnalysis[] = [];
        for (const item of [...localMatches, ...remoteMatches]) {
          const key = item.barcode || item.id;
          if (!key || seen.has(key)) continue;
          seen.add(key);
          merged.push(item);
          if (merged.length >= 6) break;
        }

        setAutocompleteResults(merged);
      } catch {
        if (reqId !== autocompleteReqIdRef.current) return;
      } finally {
        if (reqId === autocompleteReqIdRef.current) {
          setIsAutocompleteLoading(false);
        }
      }
    }, 300);
  };

  // Quick switch between products
  const handleProductSwitch = (product: ProductAnalysis) => {
    setCurrentProduct(product);
    if (product.barcode) {
      setBarcodeInput(product.barcode);
    }
    setStatusNotification(`Loaded inspection report for "${product.name}"`);
    setTimeout(() => setStatusNotification(null), 3000);
  };

  // Tab A: Smart Input Routing (Numeric Barcode OR Product Name Search)
  const handleBarcodeSubmit = async (e?: React.FormEvent, overrideQuery?: string) => {
    if (e) e.preventDefault();
    closeAutocomplete();
    setBarcodeError(null);
    setPasteError(null);

    const cleanQuery = (overrideQuery ?? barcodeInput).trim();
    if (!cleanQuery) {
      setBarcodeError('Please enter a barcode number or product name.');
      return;
    }

    // Numeric barcode (6–14 digits) -> exact barcode lookup
    if (/^\d{6,14}$/.test(cleanQuery)) {
      setNameSearchResults([]);
      setHasSearchedName(false);
      setShowPasteForm(false);
      setIsCheckingBarcode(true);
      try {
        const result = await getProductAnalysis(cleanQuery);
        setCurrentProduct(result);
        setStatusNotification(`Successfully loaded analysis for Barcode ${cleanQuery}`);
      } catch (err) {
        const message =
          err instanceof Error && err.message
            ? err.message
            : 'Product not found in Open Food Facts or Open Beauty Facts';
        setBarcodeError(message);
      } finally {
        setIsCheckingBarcode(false);
        setTimeout(() => setStatusNotification(null), 3000);
      }
      return;
    }

    // Non-numeric input -> Product Name Search across local catalog + Open Food Facts + Open Beauty Facts + Serverless Fallback
    setIsCheckingBarcode(true);
    setLastNameQuery(cleanQuery);
    setHasSearchedName(false);
    setShowPasteForm(false);
    setPasteProductName(cleanQuery);
    try {
      const localMatches = searchPopularProducts(cleanQuery);
      const remoteMatches = await searchProductsByName(cleanQuery);
      const seen = new Set<string>();
      const merged: ProductAnalysis[] = [];
      for (const item of [...localMatches, ...remoteMatches]) {
        const key = item.barcode || item.id;
        if (!key || seen.has(key)) continue;
        seen.add(key);
        merged.push(item);
      }

      // Step 3 Waterfall: Serverless `/api/scrape-product` fallback if zero matches from client DBs
      if (merged.length === 0) {
        const scraped = await fetchServerlessProductFallback({ name: cleanQuery });
        if (scraped) {
          merged.push(scraped);
        }
      }

      setNameSearchResults(merged.slice(0, 10));
      setHasSearchedName(true);
      if (merged.length > 0) {
        setStatusNotification(
          `Found ${Math.min(merged.length, 10)} matching product(s) for "${cleanQuery}"`
        );
      }
    } catch {
      const localFallback = searchPopularProducts(cleanQuery);
      setNameSearchResults(localFallback);
      setHasSearchedName(true);
    } finally {
      setIsCheckingBarcode(false);
      setTimeout(() => setStatusNotification(null), 3000);
    }
  };

  // Select a match from Autocomplete or Search Results and run safetyAnalyzer (plus optional AI enhancement)
  const handleSelectNameSearchResult = async (item: ProductAnalysis) => {
    closeAutocomplete();

    let fullProduct: ProductAnalysis;
    if (item.sourceType === 'curated_demo') {
      fullProduct = {
        ...item,
        scannedAt: new Date().toISOString(),
      };
    } else {
      const analyzed = analyzeProductSafety({
        name: item.name,
        brand: item.brand,
        category: item.category,
        ingredientsText: item.ingredientsText || 'Not listed',
        ingredientsList: item.ingredientsList || [],
        allergens: item.allergens || [],
        additives: item.additives || [],
        nutriscore: item.nutriscore,
        novaGroup: item.novaGroup,
        nutriments: item.nutriments || {
          energyKcal: null,
          fat: null,
          saturatedFat: null,
          sugars: null,
          salt: null,
          proteins: null,
          fiber: null,
        },
      });

      fullProduct = {
        ...item,
        ...analyzed,
        scannedAt: new Date().toISOString(),
      };

      if (fullProduct.sourceType === 'web_scraper' || fullProduct.needsInfo) {
        const aiEnhanced = await analyzeTextWithAiFallback({
          productName: fullProduct.name,
          rawText:
            fullProduct.ingredientsText && fullProduct.ingredientsText !== 'Not listed'
              ? fullProduct.ingredientsText
              : `${fullProduct.name} by ${fullProduct.brand}`,
          existingProduct: fullProduct,
        });
        if (aiEnhanced) {
          fullProduct = aiEnhanced;
        }
      }
    }

    saveScanToHistory(fullProduct);
    setCurrentProduct(fullProduct);
    if (fullProduct.barcode) {
      setBarcodeInput(fullProduct.barcode);
    }
    setNameSearchResults([]);
    setHasSearchedName(false);
    setShowPasteForm(false);
    setStatusNotification(
      `Analyzed "${fullProduct.name}" from ${fullProduct.source || 'SafeScan Demo'}`
    );
    setTimeout(() => setStatusNotification(null), 3500);
  };

  // Manual Paste Ingredients Analyzer (AI-first -> Local rule engine fallback)
  const handleAnalyzePastedIngredients = async (e: React.FormEvent) => {
    e.preventDefault();
    setPasteError(null);

    const rawIngredients = pasteIngredientsText.trim();
    if (!rawIngredients) {
      setPasteError('Please paste the product ingredient list to analyze.');
      return;
    }

    const displayName = pasteProductName.trim() || lastNameQuery || 'Custom Pasted Product';
    setIsAnalyzingPaste(true);

    try {
      const aiProduct = await analyzeTextWithAiFallback({
        productName: displayName,
        rawText: rawIngredients,
      });

      if (aiProduct) {
        saveScanToHistory(aiProduct);
        setCurrentProduct(aiProduct);
        setHasSearchedName(false);
        setShowPasteForm(false);
        setPasteIngredientsText('');
        setStatusNotification(`AI-analyzed pasted ingredients for "${displayName}"`);
        setTimeout(() => setStatusNotification(null), 3500);
        return;
      }

      const ingredientsList = rawIngredients
        .split(/,|;|\n/)
        .map((s) => s.trim())
        .filter(Boolean);

      const safety = analyzeProductSafety({
        name: displayName,
        brand: 'Manual Ingredient Paste',
        category: pasteCategory,
        ingredientsText: rawIngredients,
        ingredientsList,
        allergens: [],
        additives: [],
        nutriments: {
          energyKcal: null,
          fat: null,
          saturatedFat: null,
          sugars: null,
          salt: null,
          proteins: null,
          fiber: null,
        },
      });

      const { subCategory, alternatives } = getStrictCategoryAlternatives({
        productName: displayName,
        category: pasteCategory,
        ingredientsText: rawIngredients,
        currentScore: safety.score,
      });

      const manualProduct: ProductAnalysis = {
        id: `manual-paste-${Date.now()}`,
        source: 'SafeScan Demo',
        name: displayName,
        brand: 'Manual Ingredient Paste',
        category: pasteCategory,
        subCategory,
        score: safety.score,
        safetyScore: safety.safetyScore,
        ratingTier: safety.ratingTier,
        ratingLabel: safety.ratingLabel,
        summary: safety.summary,
        imageUrl:
          pasteCategory === 'cosmetic'
            ? 'https://images.unsplash.com/photo-1535585209827-a15fcdbc4c2d?auto=format&fit=crop&w=800&q=80'
            : 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?auto=format&fit=crop&w=800&q=80',
        ingredientsText: rawIngredients,
        ingredientsList,
        flaggedIngredients: safety.flaggedIngredients,
        positivePoints: safety.positivePoints,
        negativePoints: safety.negativePoints,
        legalMetrology: {
          compliant: false,
          mrp: 'Manual Paste Mode',
          netQuantity: 'Verify on physical pack',
          expiryDate: 'Verify on physical pack',
          missingFields: ['Manual ingredient paste — verify MRP, Net Qty & Expiry on carton'],
          complianceScore: 50,
          notes:
            'Ingredient analysis generated directly from pasted label text. Inspect physical package declarations per Legal Metrology Rules, 2011.',
        },
        alternatives,
        scannedAt: new Date().toISOString(),
        packVerified: false,
        needsInfo: safety.needsInfo,
      };

      saveScanToHistory(manualProduct);
      setCurrentProduct(manualProduct);
      setHasSearchedName(false);
      setShowPasteForm(false);
      setPasteIngredientsText('');
      setStatusNotification(`Analyzed pasted ingredients for "${displayName}"`);
      setTimeout(() => setStatusNotification(null), 3500);
    } finally {
      setIsAnalyzingPaste(false);
    }
  };

  // Tab B: File Selection & Validation
  const handleFileChange = (file: File) => {
    setOcrError(null);

    // Validate type
    if (!file.type.startsWith('image/')) {
      setOcrError('Only image files (JPG, PNG, WEBP) are supported.');
      return;
    }

    // Validate size (10MB max)
    if (file.size > 10 * 1024 * 1024) {
      setOcrError('Image size exceeds 10MB limit. Please upload a smaller photo.');
      return;
    }

    setSelectedFile(file);
    const objectUrl = URL.createObjectURL(file);
    setPreviewUrl(objectUrl);
  };

  // Tab B: Real Client-Side Tesseract OCR Analysis
  const handleStartOcrAnalysis = async () => {
    if (!selectedFile) return;

    setOcrError(null);
    setIsAnalyzingOcr(true);
    setOcrProgressPct(5);
    setOcrProgressText('Initializing OCR engine...');

    try {
      const result = await analyzePackageImage(
        selectedFile,
        (pct, msg) => {
          setOcrProgressPct(pct);
          setOcrProgressText(msg);
        },
        previewUrl || undefined
      );
      setCurrentProduct(result);
      const usedGemini =
        result.ocrEngine === 'gemini_vision' ||
        result.ocrMetadata?.engine === 'gemini_vision';
      const missingIngredients =
        !result.ingredientsText ||
        result.ingredientsText === 'Not listed' ||
        (result.ingredientsList || []).length === 0;

      if (missingIngredients) {
        setIsEditingIngredientsInline(true);
        setInlineCategoryDraft(result.category);
        setInlineIngredientsDraft('');
        setUnclearOcrDraft({ productId: result.id, text: '' });
        const geminiReason = result.ocrMetadata?.geminiError;
        setOcrError(
          geminiReason
            ? `Could not read ingredients clearly from photo (Gemini error: ${geminiReason}). Enter ingredients below.`
            : 'Could not read ingredients clearly from photo. Please enter ingredients manually below.'
        );
        setStatusNotification(
          'Could not read ingredients clearly from photo — Manual Ingredient Input opened below.'
        );
      } else {
        setIsEditingIngredientsInline(false);
        const engineLabel = usedGemini ? 'Gemini Vision' : 'Local OCR';
        setStatusNotification(
          `${engineLabel}: extracted structured label data for "${result.name}".`
        );
      }
    } catch (err) {
      console.warn('[SafeScan] OCR extraction failed:', err);
      setOcrError(
        'Could not read ingredients clearly from photo. Try a clearer photo or enter ingredients manually below.'
      );
    } finally {
      setIsAnalyzingOcr(false);
      setOcrProgressPct(0);
      setTimeout(() => setStatusNotification(null), 4000);
    }
  };

  // Derived OCR engine + low-confidence fallback state for current product
  const activeOcrEngine: 'gemini_vision' | 'local_ocr' | undefined =
    currentProduct.ocrEngine ||
    currentProduct.ocrMetadata?.engine ||
    (currentProduct.ocrMetadata
      ? currentProduct.aiEnhanced
        ? 'gemini_vision'
        : 'local_ocr'
      : undefined);

  const hasNoDetectedIngredients =
    !currentProduct.ingredientsText ||
    currentProduct.ingredientsText === 'Not listed' ||
    (currentProduct.ingredientsList || []).length === 0;

  const isUnclearOcrResult = Boolean(
    currentProduct.ocrMetadata &&
      (currentProduct.ocrMetadata.lowConfidence ||
        (typeof currentProduct.ocrMetadata.confidence === 'number' &&
          currentProduct.ocrMetadata.confidence < 55) ||
        hasNoDetectedIngredients)
  );

  // Never pre-fill unparsed raw OCR junk; only show verified extracted ingredients if present
  const resolvedUnclearDraftText =
    unclearOcrDraft?.productId === currentProduct.id
      ? unclearOcrDraft.text
      : currentProduct.ocrMetadata?.ingredientsText ||
        (currentProduct.ingredientsText && currentProduct.ingredientsText !== 'Not listed'
          ? currentProduct.ingredientsText
          : '');

  // Inline Re-Analyze handler for unclear / low-confidence OCR results
  const handleReanalyzeUnclearLabel = async (e: React.FormEvent) => {
    e.preventDefault();
    const draftText = resolvedUnclearDraftText.trim();
    if (!draftText) return;

    setIsReanalyzingUnclear(true);
    try {
      const textForParse = /^(?:ingredients?|composition)\b/i.test(draftText)
        ? draftText
        : `Ingredients: ${draftText}`;
      const parsed = parseLabelOcrText(textForParse, {
        confidence: 100,
        preferredName:
          currentProduct.ocrMetadata?.productName ||
          (currentProduct.name !== 'Scanned Label' ? currentProduct.name : 'Scanned Label'),
      });
      const localProduct = buildProductAnalysisFromOcr(
        parsed,
        currentProduct.imageUrl
      );

      const aiEnhanced = await analyzeTextWithAiFallback({
        productName: parsed.productName,
        rawText: draftText,
        existingProduct: localProduct,
      });

      const chosenProduct = aiEnhanced || localProduct;
      const finalProduct: ProductAnalysis = {
        ...chosenProduct,
        ocrEngine: activeOcrEngine,
        ocrMetadata: {
          ...chosenProduct.ocrMetadata,
          cleanedText: draftText,
          rawText: draftText,
          ingredientsText: draftText,
          confidence: 100,
          lowConfidence: false,
          engine: activeOcrEngine,
        },
      };

      saveScanToHistory(finalProduct);
      setCurrentProduct(finalProduct);
      setUnclearOcrDraft(null);
      setIsEditingIngredientsInline(false);
      setOcrError(null);
      setStatusNotification(`Re-analyzed ingredients for "${finalProduct.name}".`);
    } finally {
      setIsReanalyzingUnclear(false);
      setTimeout(() => setStatusNotification(null), 3000);
    }
  };

  // Inline Re-Parse & Re-Score from Edited OCR Text (AI-first -> Local regex fallback)
  const handleReanalyzeEditedOcr = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = parseLabelOcrText(editableOcrText, {
      confidence: currentProduct.ocrMetadata?.confidence,
      preferredName: editableOcrName,
    });
    const localProduct = buildProductAnalysisFromOcr(
      parsed,
      currentProduct.imageUrl
    );

    const aiEnhanced = await analyzeTextWithAiFallback({
      productName: parsed.productName,
      rawText: editableOcrText,
      existingProduct: localProduct,
    });

    const updatedProduct = aiEnhanced || localProduct;
    saveScanToHistory(updatedProduct);
    setCurrentProduct(updatedProduct);
    setIsEditingOcrText(false);
    setStatusNotification(`Re-scored "${updatedProduct.name}" from edited label text.`);
    setTimeout(() => setStatusNotification(null), 3000);
  };

  // PDF Audit Report Download Handler
  const handleDownloadPdf = async () => {
    setIsDownloadingPdf(true);
    try {
      await downloadAuditReport(currentProduct.id, currentProduct);
      setStatusNotification(`Downloaded statutory audit report for "${currentProduct.name}" (PDF).`);
    } catch {
      setStatusNotification('PDF download failed. Please try again.');
    } finally {
      setIsDownloadingPdf(false);
      setTimeout(() => setStatusNotification(null), 3000);
    }
  };

  // Deep AI Safety & Label Audit Handler (tries Gemini serverless first, gracefully runs local deep audit)
  const handleRunDeepAiAudit = async () => {
    setIsRunningDeepAi(true);
    try {
      const contextText =
        currentProduct.ingredientsText && currentProduct.ingredientsText !== 'Not listed'
          ? currentProduct.ingredientsText
          : `${currentProduct.name} by ${currentProduct.brand}. ${currentProduct.summary}`;

      const aiProduct = await analyzeTextWithAiFallback({
        productName: currentProduct.name,
        rawText: contextText,
        existingProduct: currentProduct,
      });

      if (aiProduct) {
        saveScanToHistory(aiProduct);
        setCurrentProduct(aiProduct);
        setStatusNotification(`Gemini AI Deep Safety Audit complete for "${aiProduct.name}"!`);
        return;
      }

      // Clean local deep audit fallback if GEMINI_API_KEY is absent/rate-limited
      const localSafety = analyzeProductSafety({
        name: currentProduct.name,
        brand: currentProduct.brand,
        category: currentProduct.category,
        ingredientsText: contextText,
        ingredientsList: currentProduct.ingredientsList || [],
        allergens: currentProduct.allergens || [],
        additives: currentProduct.additives || [],
        nutriscore: currentProduct.nutriScore || currentProduct.nutriscore,
        novaGroup: currentProduct.novaGroup,
        nutriments: currentProduct.nutriments || {
          energyKcal: null,
          fat: null,
          saturatedFat: null,
          sugars: null,
          salt: null,
          proteins: null,
          fiber: null,
        },
      });

      const strictAlts = getStrictCategoryAlternatives({
        productName: currentProduct.name,
        brand: currentProduct.brand,
        category: currentProduct.category,
        categories: currentProduct.categories,
        ingredientsText: contextText,
        currentScore: localSafety.score,
      });

      const refreshed: ProductAnalysis = {
        ...currentProduct,
        ...localSafety,
        subCategory: strictAlts.subCategory,
        canonicalCategory: strictAlts.subCategory,
        alternatives: strictAlts.alternatives,
        scannedAt: new Date().toISOString(),
      };
      saveScanToHistory(refreshed);
      setCurrentProduct(refreshed);
      setStatusNotification(
        `Deep local safety audit refreshed for "${refreshed.name}". (Add GEMINI_API_KEY on Vercel for Gemini AI insights.)`
      );
    } finally {
      setIsRunningDeepAi(false);
      setTimeout(() => setStatusNotification(null), 3500);
    }
  };

  // Copy Formatted Audit Summary to Clipboard
  const handleCopyAuditSummary = async () => {
    const verdict =
      currentProduct.aiVerdict ||
      (currentProduct.score >= 75 ? 'Safe' : currentProduct.score >= 50 ? 'Attention' : 'Flagged');
    const flaggedLines =
      currentProduct.flaggedIngredients.length > 0
        ? currentProduct.flaggedIngredients
            .map((f) => `- [${f.hazardLevel.toUpperCase()}] ${f.name}: ${f.reason}`)
            .join('\n')
        : '- None detected';
    const dietaryList = detectAllergenAndDietaryBadges({
      name: currentProduct.name,
      category: currentProduct.category,
      ingredientsText: currentProduct.ingredientsText,
      ingredientsList: currentProduct.ingredientsList,
      allergens: currentProduct.allergens,
      nutriments: currentProduct.nutriments,
    });
    const allergenSummary =
      dietaryList.length > 0 ? dietaryList.map((b) => b.label).join(', ') : 'None flagged';

    const reportText = [
      `SafeScan & PackCheck AI — Audit Summary`,
      `Product: ${currentProduct.name} (${currentProduct.brand})`,
      `Barcode / ID: ${currentProduct.barcode || currentProduct.id}`,
      `Score: ${currentProduct.score}/100 | Verdict: ${verdict} (${currentProduct.ratingLabel})`,
      `Allergens & Dietary: ${allergenSummary}`,
      `Legal Metrology (PCR 2011): ${
        currentProduct.legalMetrology.compliant ? 'Compliant' : 'Needs Review'
      } | MRP: ${currentProduct.legalMetrology.mrp || 'N/A'} | Net Qty: ${
        currentProduct.legalMetrology.netQuantity || 'N/A'
      } | Expiry: ${currentProduct.legalMetrology.expiryDate || 'Not listed'}`,
      `Manufacturer: ${currentProduct.legalMetrology.manufacturerName || 'Not listed'}`,
      `Flagged Chemicals / Alerts:\n${flaggedLines}`,
    ].join('\n');

    try {
      await navigator.clipboard?.writeText(reportText);
      setCopiedSummary(true);
      setStatusNotification('Copied formatted audit summary to clipboard!');
      setTimeout(() => {
        setCopiedSummary(false);
        setStatusNotification(null);
      }, 2500);
    } catch {
      setStatusNotification('Could not access clipboard.');
      setTimeout(() => setStatusNotification(null), 2500);
    }
  };

  // Inline Edit & Re-Score Ingredients on ANY Product
  const handleSaveInlineIngredients = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanedText = inlineIngredientsDraft.trim();
    if (!cleanedText) return;

    setIsSavingInlineIngredients(true);
    try {
      const aiProduct = await analyzeTextWithAiFallback({
        productName: currentProduct.name,
        rawText: cleanedText,
        existingProduct: {
          ...currentProduct,
          category: inlineCategoryDraft,
          ingredientsText: cleanedText,
        },
      });

      if (aiProduct) {
        saveScanToHistory(aiProduct);
        setCurrentProduct(aiProduct);
        setIsEditingIngredientsInline(false);
        setStatusNotification(`AI re-scored "${aiProduct.name}" from updated ingredients!`);
        return;
      }

      const ingredientsList = cleanedText
        .split(/,|;|\n/)
        .map((s) => s.trim())
        .filter(Boolean);

      const safety = analyzeProductSafety({
        name: currentProduct.name,
        brand: currentProduct.brand,
        category: inlineCategoryDraft,
        ingredientsText: cleanedText,
        ingredientsList,
        allergens: currentProduct.allergens || [],
        additives: currentProduct.additives || [],
        nutriscore: currentProduct.nutriScore || currentProduct.nutriscore,
        novaGroup: currentProduct.novaGroup,
        nutriments: currentProduct.nutriments || {
          energyKcal: null,
          fat: null,
          saturatedFat: null,
          sugars: null,
          salt: null,
          proteins: null,
          fiber: null,
        },
      });

      const strictAlts = getStrictCategoryAlternatives({
        productName: currentProduct.name,
        brand: currentProduct.brand,
        category: inlineCategoryDraft,
        categories: currentProduct.categories,
        ingredientsText: cleanedText,
        currentScore: safety.score,
      });

      const updated: ProductAnalysis = {
        ...currentProduct,
        category: inlineCategoryDraft,
        subCategory: strictAlts.subCategory,
        canonicalCategory: strictAlts.subCategory,
        ingredientsText: cleanedText,
        ingredientsList,
        ...safety,
        alternatives: strictAlts.alternatives,
        scannedAt: new Date().toISOString(),
      };

      saveScanToHistory(updated);
      setCurrentProduct(updated);
      setIsEditingIngredientsInline(false);
      setStatusNotification(`Re-scored "${updated.name}" with updated ingredients!`);
    } finally {
      setIsSavingInlineIngredients(false);
      setTimeout(() => setStatusNotification(null), 3000);
    }
  };

  // Personalized Allergen & Health Alert Detection
  const detectPersonalizedAlerts = () => {
    const alerts: Array<{ ingredient: string; userPreference: string; reason: string }> = [];

    const userAllergies = userProfile.allergies || [];
    const flagged = currentProduct.flaggedIngredients || [];

    for (const item of flagged) {
      const ingNameLower = item.name.toLowerCase();

      // Check Sulfate allergy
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

      // Check Paraben allergy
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

      // Check Dye allergy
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

      // Check Lactose preference if food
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
  const dietaryBadges = detectAllergenAndDietaryBadges({
    name: currentProduct.name,
    category: currentProduct.category,
    ingredientsText: currentProduct.ingredientsText,
    ingredientsList: currentProduct.ingredientsList,
    allergens: currentProduct.allergens,
    nutriments: currentProduct.nutriments,
  });

  return (
    <div className="space-y-10 pb-16 font-sans">
      {/* YUKA-STYLE SPLIT HERO WITH SPROUT MASCOT SCENE */}
      <section className="bg-gradient-to-b from-[#F9FAF8] via-white to-white border-b border-neutral-100/90 pt-10 sm:pt-14 pb-12 px-4 sm:px-6 lg:px-8">
        <div className="max-w-7xl mx-auto">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:gap-12 items-center">
            {/* Left Side: Editorial Headline, Subtitle, & Primary CTAs */}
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
                Scan food barcodes or snap cosmetic product labels. SafeScan decodes nutritional
                density, hidden toxic chemicals, and checks mandatory Indian Legal Metrology
                declarations (MRP, Expiry, FSSAI) with zero commercial advertising.
              </p>

              {/* Primary CTAs */}
              <div className="flex flex-wrap items-center gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => {
                    const el = document.getElementById('scanner-card');
                    el?.scrollIntoView({ behavior: 'smooth' });
                  }}
                  className="inline-flex items-center gap-2 px-6 py-3.5 rounded-2xl text-sm font-extrabold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-sm hover:shadow-md transition-all active:scale-[0.98]"
                >
                  <Barcode className="w-4 h-4" />
                  <span>Scan a Product Now</span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    const nextProduct =
                      currentProduct.id === mockFoodProduct.id
                        ? mockCosmeticProduct
                        : mockFoodProduct;
                    handleProductSwitch(nextProduct);
                  }}
                  className="inline-flex items-center gap-2 px-5 py-3.5 rounded-2xl text-sm font-bold bg-[#F9FAF8] hover:bg-neutral-100 text-neutral-800 border border-neutral-200 transition-all active:scale-[0.98]"
                >
                  <RefreshCw className="w-4 h-4 text-[#27AE60]" />
                  <span>Try Sample Scan</span>
                </button>
              </div>

              {/* Quick Sample Selector Pills */}
              <div className="pt-2 flex flex-wrap items-center gap-2 text-xs">
                <span className="text-neutral-400 font-semibold text-[11px] uppercase tracking-wider">
                  Quick test samples:
                </span>
                <button
                  type="button"
                  onClick={() => handleProductSwitch(mockFoodProduct)}
                  className={`px-3 py-1.5 rounded-xl font-bold transition-all ${
                    currentProduct.id === mockFoodProduct.id
                      ? 'bg-[#1E8449] text-white shadow-2xs'
                      : 'bg-white text-neutral-700 border border-neutral-200 hover:border-emerald-300'
                  }`}
                >
                  Amul Milk (92/100)
                </button>
                <button
                  type="button"
                  onClick={() => handleProductSwitch(mockCosmeticProduct)}
                  className={`px-3 py-1.5 rounded-xl font-bold transition-all ${
                    currentProduct.id === mockCosmeticProduct.id
                      ? 'bg-[#E74C3C] text-white shadow-2xs'
                      : 'bg-white text-neutral-700 border border-neutral-200 hover:border-rose-300'
                  }`}
                >
                  Herbal Silk Shampoo (38/100)
                </button>
              </div>
            </div>

            {/* Right Side: HeroMascotScene */}
            <div className="lg:col-span-5 flex justify-center">
              <HeroMascotScene
                activeProduct={currentProduct}
                onToggleProduct={() => {
                  const nextProduct =
                    currentProduct.id === mockFoodProduct.id
                      ? mockCosmeticProduct
                      : mockFoodProduct;
                  handleProductSwitch(nextProduct);
                }}
              />
            </div>
          </div>
        </div>
      </section>

      {/* INTERACTIVE SCANNER CARD (SCAN STATS + SEARCH/CAMERA + PHOTO OCR TABS) */}
      <section
        id="scanner-card"
        className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 scroll-mt-24"
      >
        <div className="bg-white rounded-3xl border border-neutral-200/90 p-5 sm:p-6 shadow-sm">
          {/* Reconciled Local Scan Statistics Bar + Tab Navigation */}
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 border-b border-neutral-100 pb-4 mb-5">
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => setActiveTab('barcode')}
                className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs sm:text-sm font-bold transition-all ${
                  activeTab === 'barcode'
                    ? 'bg-[#27AE60] text-white shadow-sm'
                    : 'bg-[#F9FAF8] text-neutral-600 hover:text-neutral-900 border border-neutral-200'
                }`}
              >
                <Barcode className="w-4 h-4" />
                <span>Tab A — Search by Name or Barcode</span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab('ocr')}
                className={`inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs sm:text-sm font-bold transition-all ${
                  activeTab === 'ocr'
                    ? 'bg-[#27AE60] text-white shadow-sm'
                    : 'bg-[#F9FAF8] text-neutral-600 hover:text-neutral-900 border border-neutral-200'
                }`}
              >
                <UploadCloud className="w-4 h-4" />
                <span>Tab B — Upload Label (OCR)</span>
              </button>
            </div>

            {/* Reconciled Scan Statistics */}
            <div className="flex flex-wrap items-center gap-2 text-[11px] font-bold">
              <span className="px-2.5 py-1 rounded-lg bg-[#F9FAF8] text-neutral-700 border border-neutral-200">
                Total Scans: <span className="text-neutral-900">{scanStats.total}</span>
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-emerald-50 text-[#1E8449] border border-emerald-200">
                Safe: {scanStats.safe}
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-amber-50 text-amber-800 border border-amber-200">
                Attention: {scanStats.attention}
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-rose-50 text-[#E74C3C] border border-rose-200">
                Flagged: {scanStats.flagged}
              </span>
              {scanStats.needsInfo > 0 && (
                <span className="px-2.5 py-1 rounded-lg bg-neutral-100 text-neutral-600 border border-neutral-200">
                  Needs Info: {scanStats.needsInfo}
                </span>
              )}
            </div>
          </div>

          {/* TAB A: Search by Name or Barcode + Live Autocomplete */}
          {activeTab === 'barcode' && (
            <div className="space-y-4">
              <form onSubmit={(e) => handleBarcodeSubmit(e)} className="flex flex-col sm:flex-row gap-3">
                <div ref={searchBoxRef} className="relative flex-1">
                  <Search className="w-5 h-5 text-neutral-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    type="text"
                    value={barcodeInput}
                    onChange={(e) => handleSearchInputChange(e.target.value)}
                    onFocus={() => {
                      const trimmed = barcodeInput.trim();
                      if (trimmed.length >= 2 && !/^\d+$/.test(trimmed) && autocompleteResults.length > 0) {
                        setIsAutocompleteOpen(true);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') {
                        setIsAutocompleteOpen(false);
                      }
                    }}
                    placeholder="Search by product name or barcode (e.g., Maggi, Nutella, 3017624010701)..."
                    aria-label="Search by product name or barcode"
                    aria-expanded={isAutocompleteOpen}
                    aria-autocomplete="list"
                    className="w-full pl-11 pr-4 py-3 text-sm rounded-xl border border-neutral-200 bg-[#F9FAF8] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60] focus:border-transparent font-sans transition-all"
                  />

                  {/* Live Floating Autocomplete Suggestions Dropdown */}
                  {isAutocompleteOpen && (
                    <div
                      role="listbox"
                      className="absolute left-0 right-0 top-full mt-1.5 z-40 bg-white rounded-2xl border border-neutral-200 shadow-xl overflow-hidden animate-in fade-in duration-150"
                    >
                      <div className="px-3.5 py-2 bg-[#F9FAF8] border-b border-neutral-100 flex items-center justify-between text-[11px] font-semibold text-neutral-500">
                        <span>
                          {autocompleteResults.length > 0
                            ? `Live Suggestions (${Math.min(autocompleteResults.length, 6)})`
                            : isAutocompleteLoading
                            ? 'Looking up matching products...'
                            : 'No instant matches'}
                        </span>
                        {isAutocompleteLoading && (
                          <span className="inline-flex items-center gap-1.5 text-[#1E8449] font-bold">
                            <RefreshCw className="w-3 h-3 animate-spin text-[#27AE60]" />
                            <span>Searching...</span>
                          </span>
                        )}
                      </div>

                      {autocompleteResults.length > 0 ? (
                        <ul className="divide-y divide-neutral-100 max-h-80 overflow-y-auto">
                          {autocompleteResults.slice(0, 6).map((item) => {
                            const isCosmetic = item.category === 'cosmetic';
                            const sourceLabel = item.source || (isCosmetic ? 'Open Beauty Facts' : 'Open Food Facts');
                            return (
                              <li key={`ac-${item.sourceType || 'item'}-${item.barcode || item.id}`}>
                                <button
                                  type="button"
                                  onClick={() => handleSelectNameSearchResult(item)}
                                  className="w-full flex items-center gap-3 px-3.5 py-2.5 text-left hover:bg-[#F9FAF8] transition-colors group"
                                >
                                  <img
                                    src={item.image || item.imageUrl}
                                    alt={item.name}
                                    className="w-10 h-10 rounded-lg object-cover bg-[#F9FAF8] border border-neutral-200/70 shrink-0"
                                  />
                                  <div className="min-w-0 flex-1">
                                    <div className="flex items-center justify-between gap-2">
                                      <p className="text-xs sm:text-sm font-bold text-neutral-900 truncate group-hover:text-[#1E8449]">
                                        {item.name}
                                      </p>
                                      <span className="text-[11px] font-extrabold text-neutral-700 shrink-0">
                                        {item.score}/100
                                      </span>
                                    </div>
                                    <div className="flex items-center flex-wrap gap-1.5 mt-0.5 text-[11px] text-neutral-500">
                                      <span className="truncate max-w-[140px]">{item.brand}</span>
                                      {item.barcode && (
                                        <>
                                          <span>•</span>
                                          <span className="font-mono text-[10px] text-neutral-400">
                                            {item.barcode}
                                          </span>
                                        </>
                                      )}
                                      <span
                                        className={`px-1.5 py-0.5 rounded-md text-[10px] font-bold capitalize ${
                                          isCosmetic
                                            ? 'bg-amber-50 text-amber-800 border border-amber-200'
                                            : 'bg-emerald-50 text-[#1E8449] border border-emerald-200'
                                        }`}
                                      >
                                        {item.category === 'cosmetic' ? 'Cosmetic' : 'Food'}
                                      </span>
                                      <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-neutral-100 text-neutral-600">
                                        {sourceLabel === 'SafeScan Demo' ? 'Catalog' : sourceLabel}
                                      </span>
                                    </div>
                                  </div>
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                      ) : !isAutocompleteLoading ? (
                        <div className="px-4 py-3 text-xs text-neutral-500">
                          No instant suggestions for &quot;{barcodeInput.trim()}&quot;. Press{' '}
                          <span className="font-bold text-[#1E8449]">Search</span> for web search &amp; manual ingredient paste options.
                        </div>
                      ) : null}
                    </div>
                  )}
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => {
                      closeAutocomplete();
                      setIsCameraModalOpen(true);
                    }}
                    className="inline-flex items-center justify-center gap-2 px-4 py-3 rounded-xl text-xs sm:text-sm font-bold bg-[#F9FAF8] hover:bg-neutral-100 text-neutral-800 border border-neutral-200 transition-all active:scale-[0.98]"
                    title="Scan Barcode with Camera"
                  >
                    <Camera className="w-4 h-4 text-[#27AE60]" />
                    <span>Scan Barcode</span>
                  </button>

                  <button
                    type="submit"
                    disabled={isCheckingBarcode}
                    className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-xl text-xs sm:text-sm font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-sm transition-all active:scale-[0.98] disabled:opacity-60 flex-1 sm:flex-initial"
                  >
                    {isCheckingBarcode ? (
                      <>
                        <RefreshCw className="w-4 h-4 animate-spin" />
                        <span>Searching...</span>
                      </>
                    ) : (
                      <>
                        <Search className="w-4 h-4" />
                        <span>Search</span>
                      </>
                    )}
                  </button>
                </div>
              </form>

              {/* Helper Text */}
              <p className="text-xs text-neutral-500">
                Search by product name, enter a barcode number, or use the camera scanner.
              </p>

              {/* Barcode Not-Found Error + Actionable OCR / Manual Paste Prompt */}
              {barcodeError && (
                <div className="rounded-2xl border border-rose-200 bg-rose-50/70 p-4 space-y-2.5 animate-in fade-in">
                  <p className="text-xs text-rose-700 font-bold flex items-center gap-1.5">
                    <AlertOctagon className="w-4 h-4 shrink-0" />
                    <span>{barcodeError}</span>
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setActiveTab('ocr')}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-2xs transition-all"
                    >
                      <UploadCloud className="w-3.5 h-3.5" />
                      <span>Upload Back-Label Photo (OCR)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setHasSearchedName(true);
                        setNameSearchResults([]);
                        setShowPasteForm(true);
                      }}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-white text-neutral-800 border border-rose-200 hover:border-rose-300 shadow-2xs transition-all"
                    >
                      <ClipboardList className="w-3.5 h-3.5 text-[#27AE60]" />
                      <span>Paste Ingredients Manually</span>
                    </button>
                  </div>
                </div>
              )}

              {/* Clickable Name Search Results Grid */}
              {nameSearchResults.length > 0 && (
                <div className="rounded-2xl border border-emerald-200/80 bg-[#F9FAF8] p-4 space-y-3 animate-in fade-in">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-bold text-neutral-700">
                      Matching Products for <span className="text-[#1E8449]">"{lastNameQuery}"</span> ({nameSearchResults.length})
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setNameSearchResults([]);
                        setHasSearchedName(false);
                      }}
                      className="inline-flex items-center gap-1 text-[11px] font-semibold text-neutral-500 hover:text-neutral-800 px-2 py-1 rounded-lg hover:bg-white transition-colors"
                    >
                      <X className="w-3.5 h-3.5" />
                      <span>Dismiss</span>
                    </button>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 max-h-80 overflow-y-auto pr-1">
                    {nameSearchResults.map((item) => {
                      const isBeauty = item.source === 'Open Beauty Facts';
                      return (
                        <button
                          key={`${item.source}-${item.barcode}`}
                          type="button"
                          onClick={() => handleSelectNameSearchResult(item)}
                          className="flex items-center gap-3 p-2.5 rounded-xl bg-white border border-neutral-200/90 hover:border-[#27AE60] hover:shadow-xs text-left transition-all group"
                        >
                          <img
                            src={item.image || item.imageUrl}
                            alt={item.name}
                            className="w-12 h-12 rounded-lg object-cover bg-[#F9FAF8] border border-neutral-100 shrink-0"
                          />
                          <div className="min-w-0 flex-1 space-y-0.5">
                            <p className="text-xs font-bold text-neutral-900 truncate group-hover:text-[#1E8449]">
                              {item.name}
                            </p>
                            <p className="text-[11px] text-neutral-500 truncate">{item.brand}</p>
                            <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
                              <span
                                className={`px-1.5 py-0.5 rounded-md text-[10px] font-bold ${
                                  isBeauty
                                    ? 'bg-amber-50 text-amber-800 border border-amber-200'
                                    : 'bg-emerald-50 text-[#1E8449] border border-emerald-200'
                                }`}
                              >
                                {item.source || 'Open Food Facts'}
                              </span>
                              <span className="text-[10px] font-mono text-neutral-400 truncate">
                                {item.barcode}
                              </span>
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Zero-Match Web Search + Upload Label OCR + Manual Paste Fallback */}
              {hasSearchedName && nameSearchResults.length === 0 && !isCheckingBarcode && (
                <div className="rounded-2xl border border-amber-200 bg-amber-50/60 p-4 space-y-3 animate-in fade-in">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-0.5">
                      <p className="text-xs font-bold text-amber-900">
                        {lastNameQuery
                          ? `No products found matching "${lastNameQuery}" in Open Food Facts or Open Beauty Facts.`
                          : 'Upload a back-label photo or paste the ingredient list directly below.'}
                      </p>
                      <p className="text-[11px] text-amber-800">
                        Upload a back-label photo for client-side OCR, look up ingredients online, or paste them manually for instant scoring.
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      <button
                        type="button"
                        onClick={() => setActiveTab('ocr')}
                        className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-white text-[#1E8449] border border-emerald-300 hover:bg-emerald-50 shadow-2xs transition-all"
                      >
                        <UploadCloud className="w-3.5 h-3.5 text-[#27AE60]" />
                        <span>Upload Back-Label Photo (OCR)</span>
                      </button>

                      {lastNameQuery && (
                        <a
                          href={`https://www.google.com/search?q=${encodeURIComponent(
                            `${lastNameQuery} ingredients`
                          )}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-white text-neutral-800 border border-amber-300 hover:border-amber-400 shadow-2xs transition-all"
                        >
                          <ExternalLink className="w-3.5 h-3.5 text-[#27AE60]" />
                          <span>Search Web for &quot;{lastNameQuery} ingredients&quot;</span>
                        </a>
                      )}

                      <button
                        type="button"
                        onClick={() => setShowPasteForm((prev) => !prev)}
                        className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-2xs transition-all"
                      >
                        <ClipboardList className="w-3.5 h-3.5" />
                        <span>Paste Ingredients to Analyze</span>
                      </button>
                    </div>
                  </div>

                  {showPasteForm && (
                    <form
                      onSubmit={handleAnalyzePastedIngredients}
                      className="pt-3 border-t border-amber-200/80 space-y-3"
                    >
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                        <div className="sm:col-span-2">
                          <label className="block text-[11px] font-bold text-neutral-700 mb-1">
                            Product Name
                          </label>
                          <input
                            type="text"
                            value={pasteProductName}
                            onChange={(e) => setPasteProductName(e.target.value)}
                            placeholder="e.g., Cetaphil Gentle Skin Cleanser"
                            className="w-full px-3 py-2 text-xs rounded-xl border border-neutral-200 bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60]"
                          />
                        </div>

                        <div>
                          <label className="block text-[11px] font-bold text-neutral-700 mb-1">
                            Category
                          </label>
                          <select
                            value={pasteCategory}
                            onChange={(e) => setPasteCategory(e.target.value as ProductCategory)}
                            className="w-full px-3 py-2 text-xs rounded-xl border border-neutral-200 bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60]"
                          >
                            <option value="food">Food / Beverage</option>
                            <option value="cosmetic">Cosmetic / Personal Care</option>
                          </select>
                        </div>
                      </div>

                      <div>
                        <label className="block text-[11px] font-bold text-neutral-700 mb-1">
                          Paste Ingredient List
                        </label>
                        <textarea
                          rows={3}
                          value={pasteIngredientsText}
                          onChange={(e) => {
                            setPasteIngredientsText(e.target.value);
                            if (pasteError) setPasteError(null);
                          }}
                          placeholder="Paste comma-separated ingredients here (e.g., Aqua, Sodium Laureth Sulfate, Methylparaben, Glycerin)..."
                          className="w-full px-3 py-2 text-xs rounded-xl border border-neutral-200 bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60] font-mono"
                        />
                      </div>

                      {pasteError && (
                        <p className="text-xs text-rose-600 font-medium flex items-center gap-1.5">
                          <AlertOctagon className="w-3.5 h-3.5" />
                          <span>{pasteError}</span>
                        </p>
                      )}

                      <div className="flex items-center justify-end gap-2">
                        <button
                          type="button"
                          onClick={() => setShowPasteForm(false)}
                          className="px-3.5 py-2 rounded-xl text-xs font-semibold text-neutral-600 hover:bg-white transition-colors"
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          disabled={isAnalyzingPaste}
                          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-xs transition-all disabled:opacity-60"
                        >
                          {isAnalyzingPaste ? (
                            <>
                              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                              <span>Analyzing...</span>
                            </>
                          ) : (
                            <>
                              <Sparkles className="w-3.5 h-3.5" />
                              <span>Analyze Ingredients</span>
                            </>
                          )}
                        </button>
                      </div>
                    </form>
                  )}
                </div>
              )}

              {/* Helpful Quick Test Samples */}
              <div className="flex flex-wrap items-center gap-2 pt-1 text-xs text-neutral-500">
                <span className="font-semibold text-neutral-400">Quick Test Samples:</span>
                <button
                  type="button"
                  onClick={() => {
                    setBarcodeInput('8901262010058');
                    handleProductSwitch(mockFoodProduct);
                  }}
                  className="px-2.5 py-1 rounded-lg bg-[#F9FAF8] border border-neutral-200 hover:border-emerald-300 font-mono text-[11px] text-neutral-700"
                >
                  8901262010058 (Amul Milk)
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setBarcodeInput('8904005928114');
                    handleProductSwitch(mockCosmeticProduct);
                  }}
                  className="px-2.5 py-1 rounded-lg bg-[#F9FAF8] border border-neutral-200 hover:border-rose-300 font-mono text-[11px] text-neutral-700"
                >
                  8904005928114 (Herbal Silk Shampoo)
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setBarcodeInput('8901262031164');
                    handleBarcodeSubmit(undefined, '8901262031164');
                  }}
                  className="px-2.5 py-1 rounded-lg bg-[#F9FAF8] border border-neutral-200 hover:border-emerald-300 font-mono text-[11px] text-neutral-700"
                >
                  8901262031164 (Generic EAN-13)
                </button>
              </div>
            </div>
          )}

          {/* TAB B: Label Photo Upload (OCR Fallback) */}
          {activeTab === 'ocr' && (
            <div className="space-y-4">
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragActive(true);
                }}
                onDragLeave={() => setDragActive(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragActive(false);
                  if (e.dataTransfer.files && e.dataTransfer.files[0]) {
                    handleFileChange(e.dataTransfer.files[0]);
                  }
                }}
                onClick={() => fileInputRef.current?.click()}
                className={`p-6 sm:p-8 rounded-2xl border-2 border-dashed text-center cursor-pointer transition-all ${
                  dragActive
                    ? 'border-[#27AE60] bg-[#27AE60]/5'
                    : 'border-neutral-200 hover:border-emerald-300 bg-[#F9FAF8]'
                }`}
              >
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  onChange={(e) => {
                    if (e.target.files && e.target.files[0]) {
                      handleFileChange(e.target.files[0]);
                    }
                  }}
                  className="hidden"
                />

                {previewUrl ? (
                  <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
                    <img
                      src={previewUrl}
                      alt="Uploaded package preview"
                      className="w-24 h-24 object-cover rounded-xl border border-neutral-300 shadow-xs"
                    />
                    <div className="text-left">
                      <p className="text-xs font-bold text-neutral-900">{selectedFile?.name}</p>
                      <p className="text-[11px] text-neutral-500">
                        {((selectedFile?.size || 0) / (1024 * 1024)).toFixed(2)} MB • Ready for OCR processing
                      </p>
                      <span className="text-[11px] text-[#27AE60] font-semibold mt-1 inline-block">
                        Click to select a different photo
                      </span>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <div className="w-12 h-12 rounded-2xl bg-[#27AE60]/10 text-[#1E8449] flex items-center justify-center mx-auto">
                      <ImageIcon className="w-6 h-6 text-[#27AE60]" />
                    </div>
                    <p className="text-sm font-bold text-neutral-800">
                      Drag and drop package photo, or <span className="text-[#27AE60]">browse files</span>
                    </p>
                    <p className="text-xs text-neutral-400">
                      Supports high-resolution JPG, PNG, WEBP of back-of-pack ingredients &amp; MRP panels (max 10MB)
                    </p>
                  </div>
                )}
              </div>

              {ocrError && (
                <p className="text-xs text-rose-600 font-medium flex items-center gap-1.5 animate-in fade-in">
                  <AlertOctagon className="w-3.5 h-3.5" />
                  <span>{ocrError}</span>
                </p>
              )}

              {/* Real-Time Tesseract OCR Progress Bar */}
              {isAnalyzingOcr && (
                <div className="p-4 rounded-2xl bg-emerald-50/70 border border-emerald-200 space-y-2.5 animate-in fade-in">
                  <div className="flex items-center justify-between text-xs font-bold text-[#1E8449]">
                    <span className="flex items-center gap-2">
                      <RefreshCw className="w-4 h-4 animate-spin text-[#27AE60]" />
                      <span>{ocrProgressText}</span>
                    </span>
                    <span>{ocrProgressPct}%</span>
                  </div>

                  {/* Live Progress Bar */}
                  <div className="w-full bg-emerald-100 rounded-full h-2.5 overflow-hidden">
                    <div
                      className="bg-[#27AE60] h-full transition-all duration-300 ease-out"
                      style={{ width: `${ocrProgressPct}%` }}
                    />
                  </div>
                  <p className="text-[11px] text-emerald-800">
                    Extracting Product Name, Ingredients, MRP, Net Quantity, Expiry, Manufacturer &amp; FSSAI metadata in your browser.
                  </p>
                </div>
              )}

              {/* Analyze Button */}
              <div className="flex items-center justify-between pt-1">
                <span className="text-xs text-neutral-400">
                  Extracts text, identifies FSSAI numbers, verifies Rule 6 MRP, and audits ingredients.
                </span>

                <button
                  type="button"
                  onClick={handleStartOcrAnalysis}
                  disabled={!selectedFile || isAnalyzingOcr}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-xs sm:text-sm font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-sm transition-all active:scale-[0.98] disabled:opacity-50"
                >
                  <Sparkles className="w-4 h-4" />
                  <span>Run OCR Analysis</span>
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Toast Notification */}
        {statusNotification && (
          <div className="mt-4 p-3.5 rounded-xl bg-emerald-50 text-[#1E8449] text-xs font-bold flex items-center gap-2 animate-in fade-in border border-emerald-200 shadow-2xs">
            <CheckCircle className="w-4 h-4 text-[#27AE60]" />
            <span>{statusNotification}</span>
          </div>
        )}
      </section>

      {/* MAIN INSPECTION RESULT CONTAINER */}
      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
        {/* PROMINENT RED PERSONALIZED ALLERGEN ALERT BANNER */}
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
                    Profile: {userProfile.skinType || 'Sensitive'}
                  </span>
                </div>

                <p className="text-xs text-rose-800 mt-1 leading-relaxed">
                  This product formulation contains ingredients that directly conflict with your
                  saved household allergies or skin profile:
                </p>

                <div className="mt-3 space-y-1.5">
                  {personalAlerts.map((alert, i) => (
                    <div
                      key={i}
                      className="p-2.5 rounded-xl bg-white/90 border border-rose-200 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-xs"
                    >
                      <span className="font-bold text-rose-900">
                        {alert.ingredient}
                      </span>
                      <span className="text-rose-700 font-medium">
                        Triggered by: <span className="underline font-semibold">{alert.userPreference}</span>
                      </span>
                    </div>
                  ))}
                </div>

                <div className="mt-3 flex items-center justify-between text-xs pt-1">
                  <span className="text-rose-700 font-semibold">
                    Recommendation: Consider switching to one of the verified sulfate/paraben-free alternatives below.
                  </span>
                  <a
                    href="/profile"
                    className="text-rose-900 font-bold hover:underline inline-flex items-center gap-1"
                  >
                    Update Allergens <ArrowRight className="w-3 h-3" />
                  </a>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Product Details Header with Deep AI Audit, Copy Summary & Download PDF */}
        <div className="bg-white p-4 sm:p-5 rounded-2xl border border-neutral-200/80 shadow-xs space-y-3">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-neutral-400">
                Verified Scan Report:
              </span>
              <span className="text-sm font-bold text-neutral-900">
                {currentProduct.name}
              </span>
              {activeOcrEngine === 'gemini_vision' ? (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-[#1E8449] border border-emerald-200">
                  <Sparkles className="w-3 h-3 text-[#27AE60]" />
                  <span>Gemini Vision</span>
                </span>
              ) : activeOcrEngine === 'local_ocr' ? (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-800 border border-amber-200">
                  <FileText className="w-3 h-3 text-amber-600" />
                  <span>Local OCR</span>
                </span>
              ) : currentProduct.aiEnhanced ? (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-[#1E8449] border border-emerald-200">
                  <Sparkles className="w-3 h-3 text-[#27AE60]" />
                  <span>Powered by Gemini AI</span>
                </span>
              ) : null}
              {activeOcrEngine === 'local_ocr' && currentProduct.ocrMetadata?.geminiError && (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-rose-50 text-rose-700 border border-rose-200">
                  Gemini failed: {currentProduct.ocrMetadata.geminiError}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {/* Deep AI Safety & Label Audit Button */}
              <button
                type="button"
                onClick={handleRunDeepAiAudit}
                disabled={isRunningDeepAi}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-emerald-50 hover:bg-emerald-100 text-[#1E8449] border border-emerald-200 shadow-2xs transition-all active:scale-[0.98] disabled:opacity-60"
              >
                {isRunningDeepAi ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin text-[#27AE60]" />
                    <span>Running AI Audit...</span>
                  </>
                ) : (
                  <>
                    <Wand2 className="w-3.5 h-3.5 text-[#27AE60]" />
                    <span>✨ Deep AI Safety &amp; Label Audit</span>
                  </>
                )}
              </button>

              {/* Copy Audit Summary Button */}
              <button
                type="button"
                onClick={handleCopyAuditSummary}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-[#F9FAF8] hover:bg-neutral-100 text-neutral-700 border border-neutral-200 transition-all active:scale-[0.98]"
                title="Copy formatted audit summary"
              >
                {copiedSummary ? (
                  <>
                    <Check className="w-3.5 h-3.5 text-[#27AE60]" />
                    <span className="text-[#1E8449]">Copied!</span>
                  </>
                ) : (
                  <>
                    <Copy className="w-3.5 h-3.5 text-neutral-500" />
                    <span>Copy Audit Summary</span>
                  </>
                )}
              </button>

              {/* Download PDF Audit Report Pill Button */}
              <button
                type="button"
                onClick={handleDownloadPdf}
                disabled={isDownloadingPdf}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold bg-[#1E8449] hover:bg-[#145a32] text-white shadow-xs transition-all active:scale-[0.98] disabled:opacity-60"
              >
                {isDownloadingPdf ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>Generating PDF...</span>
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
                  setStatusNotification('Copied inspection report link to clipboard.');
                  setTimeout(() => setStatusNotification(null), 2500);
                }}
                className="p-2 rounded-xl border border-neutral-200 text-neutral-400 hover:text-neutral-700 transition-colors"
                title="Share Report"
              >
                <Share2 className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Allergen & Dietary Alert Badges Row */}
          {dietaryBadges.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 pt-3 border-t border-neutral-100">
              <span className="text-[11px] font-bold uppercase tracking-wider text-neutral-400 mr-1">
                Allergens &amp; Dietary Alerts:
              </span>
              {dietaryBadges.map((badge) => {
                const badgeStyles =
                  badge.tone === 'veg'
                    ? 'bg-emerald-50 text-[#1E8449] border-emerald-200'
                    : badge.tone === 'nonveg' || badge.tone === 'danger'
                    ? 'bg-rose-50 text-[#E74C3C] border-rose-200'
                    : badge.tone === 'warning'
                    ? 'bg-amber-50 text-amber-800 border-amber-200'
                    : 'bg-blue-50 text-blue-700 border-blue-200';
                return (
                  <span
                    key={badge.id}
                    className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-bold border ${badgeStyles}`}
                  >
                    <span
                      className={`w-2 h-2 rounded-full ${
                        badge.tone === 'veg'
                          ? 'bg-[#27AE60]'
                          : badge.tone === 'nonveg' || badge.tone === 'danger'
                          ? 'bg-[#E74C3C]'
                          : badge.tone === 'warning'
                          ? 'bg-[#F39C12]'
                          : 'bg-blue-500'
                      }`}
                    />
                    <span>{badge.label}</span>
                  </span>
                );
              })}
            </div>
          )}
        </div>

        {/* Product Grid Columns */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          {/* Left Column: Visuals & Yuka Score Gauge */}
          <div className="lg:col-span-5 space-y-6">
            <div className="bg-white rounded-3xl border border-neutral-200/80 p-6 shadow-xs flex flex-col items-center text-center relative overflow-hidden">
              {/* Product Badge Pill */}
              <div className="w-full flex items-center justify-between mb-4">
                <div className="flex items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider bg-neutral-100 text-neutral-600">
                    <Tag className="w-3 h-3" />
                    {currentProduct.category}
                  </span>
                  {currentProduct.aiEnhanced && (
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[10px] font-bold bg-emerald-50 text-[#1E8449] border border-emerald-200">
                      <Sparkles className="w-3 h-3 text-[#27AE60]" />
                      <span>AI Enhanced</span>
                    </span>
                  )}
                </div>

                <span className="text-[11px] font-mono text-neutral-400">
                  EAN: {currentProduct.barcode || 'N/A'}
                </span>
              </div>

              {/* Product Image */}
              <div className="relative mb-5">
                <div className="w-48 h-48 sm:w-56 sm:h-56 rounded-2xl overflow-hidden bg-[#F9FAF8] border border-neutral-200/80 p-2 shadow-inner flex items-center justify-center">
                  <img
                    src={currentProduct.imageUrl}
                    alt={currentProduct.name}
                    className="w-full h-full object-cover rounded-xl transition-transform duration-300 hover:scale-105"
                  />
                </div>
              </div>

              {/* Brand & Name */}
              <span className="text-xs font-bold uppercase tracking-widest text-[#27AE60]">
                {currentProduct.brand}
              </span>
              <h2 className="text-xl sm:text-2xl font-black text-neutral-900 tracking-tight mt-1 leading-snug">
                {currentProduct.name}
              </h2>

              {/* Yuka-Inspired Score Gauge */}
              <div className="mt-6 pt-6 border-t border-neutral-100 w-full flex flex-col items-center">
                <ScoreGauge
                  score={currentProduct.score}
                  tier={currentProduct.ratingTier}
                  label={currentProduct.ratingLabel}
                  nutriScore={currentProduct.nutriScore}
                  size="lg"
                />
              </div>

              {/* Summary Description */}
              <p className="mt-4 text-xs text-neutral-600 leading-relaxed bg-[#F9FAF8] p-3.5 rounded-2xl border border-neutral-200/60 text-left">
                {currentProduct.summary}
              </p>
            </div>

            {/* Packaging Verification Box */}
            <div className="p-4 rounded-2xl bg-[#F9FAF8] border border-neutral-200/80 text-xs space-y-2">
              <div className="flex items-center justify-between text-neutral-600">
                <span className="font-semibold">Statutory Standard:</span>
                <span className="font-mono text-neutral-800">
                  {currentProduct.category === 'food' ? 'FSSAI Standards 2011' : 'BIS IS 7884 / Drugs & Cosmetics'}
                </span>
              </div>
              <div className="flex items-center justify-between text-neutral-600">
                <span className="font-semibold">Analyzed At:</span>
                <span>{new Date(currentProduct.scannedAt || '').toLocaleString('en-IN')}</span>
              </div>
              <div className="flex items-center justify-between text-neutral-600">
                <span className="font-semibold">Data Source:</span>
                <span className="font-bold text-[#1E8449]">
                  {activeOcrEngine === 'gemini_vision'
                    ? 'Gemini Vision'
                    : activeOcrEngine === 'local_ocr'
                    ? currentProduct.ocrMetadata?.confidence
                      ? `Local OCR (${currentProduct.ocrMetadata.confidence}%)`
                      : 'Local OCR'
                    : currentProduct.aiEnhanced
                    ? 'Gemini AI + SafeScan Audit'
                    : currentProduct.ocrMetadata?.confidence
                    ? `Tesseract OCR (${currentProduct.ocrMetadata.confidence}%)`
                    : currentProduct.source || 'SafeScan Curated'}
                </span>
              </div>
            </div>
          </div>

          {/* Right Column: AI Safety Summary, Label Extraction Card, Missing Ingredients Prompt, Legal Metrology + Flagged Ingredients + Alternatives */}
          <div className="lg:col-span-7 space-y-8">
            {/* AI Safety Insights Card (with 'Powered by Gemini AI' Badge) */}
            {(currentProduct.aiEnhanced || currentProduct.aiSummary) && (
              <section className="rounded-3xl border border-emerald-200 bg-gradient-to-br from-emerald-50/70 via-white to-[#F9FAF8] p-5 sm:p-6 shadow-xs space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-neutral-900 tracking-tight flex items-center gap-2">
                    <Sparkles className="w-4 h-4 text-[#27AE60]" />
                    <span>AI Safety Insights</span>
                  </h3>
                  <div className="flex items-center gap-2">
                    {currentProduct.aiVerdict && (
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold ${
                          currentProduct.aiVerdict === 'Safe'
                            ? 'bg-emerald-100 text-[#1E8449]'
                            : currentProduct.aiVerdict === 'Attention'
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-rose-100 text-[#E74C3C]'
                        }`}
                      >
                        Verdict: {currentProduct.aiVerdict}
                      </span>
                    )}
                    <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-white text-[#1E8449] border border-emerald-200 shadow-2xs">
                      <Sparkles className="w-3 h-3 text-[#27AE60]" />
                      <span>Powered by Gemini AI</span>
                    </span>
                  </div>
                </div>
                <p className="text-xs sm:text-sm text-neutral-700 leading-relaxed">
                  {currentProduct.aiSummary || currentProduct.summary}
                </p>
              </section>
            )}

            {/* Missing Ingredients / Needs Info Actionable Prompt */}
            {currentProduct.needsInfo && (
              <section className="rounded-3xl border border-amber-200 bg-amber-50/70 p-5 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-extrabold text-amber-900">
                      Ingredients Not Listed in Public Database
                    </h3>
                    <p className="text-xs text-amber-800 mt-0.5">
                      Upload a photo of the back label for instant client-side OCR or paste the ingredient list manually to compute a complete safety score.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => {
                        setActiveTab('ocr');
                        document.getElementById('scanner-card')?.scrollIntoView({ behavior: 'smooth' });
                      }}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-2xs transition-all"
                    >
                      <UploadCloud className="w-3.5 h-3.5" />
                      <span>Upload Back-Label Photo</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setActiveTab('barcode');
                        setHasSearchedName(true);
                        setNameSearchResults([]);
                        setPasteProductName(currentProduct.name);
                        setPasteCategory(currentProduct.category);
                        setShowPasteForm(true);
                        document.getElementById('scanner-card')?.scrollIntoView({ behavior: 'smooth' });
                      }}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-white text-neutral-800 border border-amber-300 hover:border-amber-400 shadow-2xs transition-all"
                    >
                      <ClipboardList className="w-3.5 h-3.5 text-[#27AE60]" />
                      <span>Paste Ingredients</span>
                    </button>
                  </div>
                </div>
              </section>
            )}

            {/* Label Extraction Card with Inline Edit + Re-Score */}
            {currentProduct.ocrMetadata && (
              <section className="bg-white rounded-3xl border border-emerald-200/90 p-6 shadow-xs space-y-4">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-neutral-100 pb-3.5">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-bold text-neutral-900 tracking-tight flex items-center gap-2">
                        <FileText className="w-4 h-4 text-[#27AE60]" />
                        <span>Label Extraction Card</span>
                      </h3>
                      {activeOcrEngine === 'gemini_vision' ? (
                        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-[#1E8449] border border-emerald-200">
                          <Sparkles className="w-3 h-3 text-[#27AE60]" />
                          <span>Gemini Vision</span>
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-800 border border-amber-200">
                          <FileText className="w-3 h-3 text-amber-600" />
                          <span>Local OCR</span>
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-neutral-500 mt-0.5">
                      Parsed packaging fields from label image
                      {typeof currentProduct.ocrMetadata.confidence === 'number'
                        ? ` (${currentProduct.ocrMetadata.confidence}% OCR confidence)`
                        : ''}
                    </p>
                    {activeOcrEngine === 'local_ocr' && currentProduct.ocrMetadata.geminiError && (
                      <p className="text-[11px] text-rose-700 font-medium mt-1">
                        Gemini Vision fallback reason: {currentProduct.ocrMetadata.geminiError}
                      </p>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      if (!isEditingOcrText && currentProduct.ocrMetadata) {
                        setEditableOcrName(
                          currentProduct.ocrMetadata.productName || currentProduct.name
                        );
                        setEditableOcrText(
                          currentProduct.ocrMetadata.ingredientsText ||
                            (currentProduct.ingredientsText &&
                            currentProduct.ingredientsText !== 'Not listed'
                              ? currentProduct.ingredientsText
                              : '')
                        );
                      }
                      setIsEditingOcrText((prev) => !prev);
                    }}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-[#F9FAF8] hover:bg-emerald-50 text-[#1E8449] border border-emerald-200 transition-colors self-start sm:self-auto"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                    <span>{isEditingOcrText ? 'Close Editor' : 'Edit Extracted Text'}</span>
                  </button>
                </div>

                {isUnclearOcrResult && !isEditingOcrText && (
                  <form
                    onSubmit={handleReanalyzeUnclearLabel}
                    className="rounded-2xl border border-amber-200 bg-amber-50/75 p-4 space-y-3"
                  >
                    <div className="flex items-start gap-2.5">
                      <AlertOctagon className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
                      <div>
                        <p className="text-xs font-bold text-amber-950">
                          {hasNoDetectedIngredients
                            ? 'Could not read ingredients clearly from photo'
                            : 'Label text was unclear — verify or paste ingredients below'}
                        </p>
                        <p className="text-[11px] text-amber-800 mt-0.5">
                          Enter or paste the clean ingredients list from the pack below, then click Re-Analyze.
                        </p>
                      </div>
                    </div>

                    <textarea
                      rows={4}
                      value={resolvedUnclearDraftText}
                      onChange={(e) =>
                        setUnclearOcrDraft({
                          productId: currentProduct.id,
                          text: e.target.value,
                        })
                      }
                      placeholder="Ingredients: Whole wheat flour, sugar, palm oil..."
                      className="w-full px-3 py-2 text-xs rounded-xl border border-amber-200 bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60] font-mono text-neutral-900"
                    />

                    <div className="flex items-center justify-end">
                      <button
                        type="submit"
                        disabled={isReanalyzingUnclear || !resolvedUnclearDraftText.trim()}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold bg-[#27AE60] hover:bg-[#1E8449] disabled:opacity-50 text-white shadow-xs transition-colors"
                      >
                        <RefreshCw
                          className={`w-3.5 h-3.5 ${isReanalyzingUnclear ? 'animate-spin' : ''}`}
                        />
                        <span>{isReanalyzingUnclear ? 'Re-Analyzing...' : 'Re-Analyze'}</span>
                      </button>
                    </div>
                  </form>
                )}

                {isEditingOcrText ? (
                  <form onSubmit={handleReanalyzeEditedOcr} className="space-y-3">
                    <div>
                      <label className="block text-[11px] font-bold text-neutral-600 mb-1">
                        Inferred Product Name
                      </label>
                      <input
                        type="text"
                        value={editableOcrName}
                        onChange={(e) => setEditableOcrName(e.target.value)}
                        className="w-full px-3 py-2 text-xs rounded-xl border border-neutral-200 bg-[#F9FAF8] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60]"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-bold text-neutral-600 mb-1">
                        Extracted Label Text (fix any OCR typos to re-score)
                      </label>
                      <textarea
                        rows={5}
                        value={editableOcrText}
                        onChange={(e) => setEditableOcrText(e.target.value)}
                        className="w-full px-3 py-2 text-xs rounded-xl border border-neutral-200 bg-[#F9FAF8] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60] font-mono"
                      />
                    </div>
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setIsEditingOcrText(false)}
                        className="px-3.5 py-2 rounded-xl text-xs font-semibold text-neutral-600 hover:bg-neutral-100"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-xs"
                      >
                        <Sparkles className="w-3.5 h-3.5" />
                        <span>Re-Parse &amp; Re-Score</span>
                      </button>
                    </div>
                  </form>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                    <div className="p-3 rounded-xl bg-[#F9FAF8] border border-neutral-200/70">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400 block">
                        Inferred Product Name
                      </span>
                      <span className="font-bold text-neutral-900 mt-0.5 block">
                        {currentProduct.ocrMetadata.productName || currentProduct.name}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-[#F9FAF8] border border-neutral-200/70">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400 block">
                        Extracted MRP
                      </span>
                      <span className="font-bold text-neutral-900 mt-0.5 block">
                        {currentProduct.ocrMetadata.mrp || 'Not detected'}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-[#F9FAF8] border border-neutral-200/70">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400 block">
                        Net Quantity / Weight
                      </span>
                      <span className="font-bold text-neutral-900 mt-0.5 block">
                        {currentProduct.ocrMetadata.netQuantity || 'Not detected'}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-[#F9FAF8] border border-neutral-200/70">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400 block">
                        Expiry / Best Before
                      </span>
                      <span className="font-bold text-neutral-900 mt-0.5 block">
                        {currentProduct.ocrMetadata.expiryDate || 'Not detected'}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-[#F9FAF8] border border-neutral-200/70">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400 block">
                        Manufacturer / Marketed By
                      </span>
                      <span className="font-semibold text-neutral-800 mt-0.5 block">
                        {currentProduct.ocrMetadata.manufacturer || 'Not detected'}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-[#F9FAF8] border border-neutral-200/70">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-neutral-400 block">
                        FSSAI Lic. No.
                      </span>
                      <span className="font-mono font-bold text-neutral-900 mt-0.5 block">
                        {currentProduct.ocrMetadata.fssaiLicense || 'Not detected'}
                      </span>
                    </div>
                  </div>
                )}
              </section>
            )}

            {/* Legal Metrology Card */}
            <section>
              <LegalMetrologyCard
                legalMetrology={currentProduct.legalMetrology}
                category={currentProduct.category}
              />
            </section>

            {/* Ingredients Risk Assessment with Verified/Uncertain Badges & Score Breakdown */}
            <section className="bg-white rounded-3xl border border-neutral-200/80 p-6 shadow-xs">
              <FlaggedIngredientsList
                ingredients={currentProduct.flaggedIngredients}
                positivePoints={currentProduct.positivePoints}
                negativePoints={currentProduct.negativePoints}
                score={currentProduct.score}
                category={currentProduct.category}
                isCompliant={currentProduct.legalMetrology.compliant}
                scoreBreakdown={currentProduct.scoreBreakdown}
              />

              {/* Declared Ingredients Text + Inline Edit / Re-Analyze on Every Product */}
              <div className="mt-6 pt-4 border-t border-neutral-200/60 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-neutral-400">
                    Full Declared Ingredient Statement:
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      if (!isEditingIngredientsInline) {
                        setInlineIngredientsDraft(
                          currentProduct.ingredientsText &&
                            currentProduct.ingredientsText !== 'Not listed'
                            ? currentProduct.ingredientsText
                            : ''
                        );
                        setInlineCategoryDraft(currentProduct.category);
                      }
                      setIsEditingIngredientsInline((prev) => !prev);
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-xl text-[11px] font-bold bg-[#F9FAF8] hover:bg-emerald-50 text-[#1E8449] border border-emerald-200 transition-colors"
                  >
                    <Edit3 className="w-3 h-3" />
                    <span>{isEditingIngredientsInline ? 'Cancel Edit' : 'Edit Ingredients'}</span>
                  </button>
                </div>

                {isEditingIngredientsInline ? (
                  <form onSubmit={handleSaveInlineIngredients} className="space-y-3 pt-1">
                    {hasNoDetectedIngredients && currentProduct.ocrMetadata && (
                      <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2">
                        <AlertOctagon className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
                        <div>
                          <p className="font-bold">Could not read ingredients clearly from photo</p>
                          <p className="text-[11px] text-amber-800 mt-0.5">
                            Enter or paste the ingredient list manually below to compute an accurate safety score.
                          </p>
                        </div>
                      </div>
                    )}
                    <div className="flex items-center gap-2 text-xs">
                      <label className="font-bold text-neutral-600">Product Type:</label>
                      <select
                        value={inlineCategoryDraft}
                        onChange={(e) => setInlineCategoryDraft(e.target.value as ProductCategory)}
                        className="px-2.5 py-1 rounded-lg border border-neutral-200 bg-[#F9FAF8] text-xs font-semibold"
                      >
                        <option value="food">Food / Beverage</option>
                        <option value="cosmetic">Cosmetic / Personal Care</option>
                      </select>
                    </div>
                    <textarea
                      rows={4}
                      value={inlineIngredientsDraft}
                      onChange={(e) => setInlineIngredientsDraft(e.target.value)}
                      placeholder="Type or paste full ingredients list (comma-separated) to compute a fresh safety score..."
                      className="w-full p-3 text-xs rounded-xl border border-emerald-200 bg-[#F9FAF8] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#27AE60] font-mono"
                    />
                    <div className="flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setIsEditingIngredientsInline(false)}
                        className="px-3 py-1.5 rounded-xl text-xs font-semibold text-neutral-600 hover:bg-neutral-100"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={isSavingInlineIngredients || !inlineIngredientsDraft.trim()}
                        className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-bold bg-[#27AE60] hover:bg-[#1E8449] text-white shadow-xs disabled:opacity-50"
                      >
                        {isSavingInlineIngredients ? (
                          <>
                            <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                            <span>Re-Scoring...</span>
                          </>
                        ) : (
                          <>
                            <Sparkles className="w-3.5 h-3.5" />
                            <span>Save &amp; Re-Score</span>
                          </>
                        )}
                      </button>
                    </div>
                  </form>
                ) : (
                  <p className="text-xs text-neutral-600 leading-relaxed bg-[#F9FAF8] p-3 rounded-xl border border-neutral-200/60 font-mono">
                    {currentProduct.ingredientsText || 'Not listed — click "Edit Ingredients" to add ingredients manually.'}
                  </p>
                )}
              </div>
            </section>

            {/* Healthier & Cleaner Alternatives (Strict Same-Category Lock) */}
            <section className="bg-white rounded-3xl border border-neutral-200/80 p-6 shadow-xs">
              <AlternativeProductsSection
                alternatives={currentProduct.alternatives}
                category={currentProduct.category}
                currentScore={currentProduct.score}
                productName={currentProduct.name}
                canonicalCategory={currentProduct.canonicalCategory || currentProduct.subCategory}
                ingredientsText={currentProduct.ingredientsText}
              />
            </section>
          </div>
        </div>
      </main>

      {/* YUKA-STYLE EDITORIAL ALTERNATING FEATURE SHOWCASE BLOCKS */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-4">
        <FeatureShowcaseCards onSelectProduct={handleProductSwitch} />
      </section>

      {/* Live Camera Barcode Scanner Modal */}
      <CameraBarcodeScannerModal
        isOpen={isCameraModalOpen}
        onClose={() => setIsCameraModalOpen(false)}
        onBarcodeDetected={(detectedBarcode) => {
          setActiveTab('barcode');
          setBarcodeInput(detectedBarcode);
          handleBarcodeSubmit(undefined, detectedBarcode);
        }}
      />
    </div>
  );
};

export default ProductAnalysisView;
