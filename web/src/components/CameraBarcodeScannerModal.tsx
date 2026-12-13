import React, { useEffect, useRef, useState, useCallback } from 'react';
import {
  Html5Qrcode,
  Html5QrcodeScannerState,
  Html5QrcodeSupportedFormats,
} from 'html5-qrcode';
import {
  Camera,
  X,
  RefreshCw,
  AlertTriangle,
  SwitchCamera,
  Sparkles,
  Flashlight,
  Upload,
  Barcode as BarcodeIcon,
} from 'lucide-react';

interface CameraBarcodeScannerModalProps {
  isOpen: boolean;
  onClose: () => void;
  onBarcodeDetected: (barcode: string) => void;
}

const SUPPORTED_FORMATS = [
  Html5QrcodeSupportedFormats.EAN_13,
  Html5QrcodeSupportedFormats.EAN_8,
  Html5QrcodeSupportedFormats.UPC_A,
  Html5QrcodeSupportedFormats.UPC_E,
  Html5QrcodeSupportedFormats.CODE_128,
  Html5QrcodeSupportedFormats.CODE_39,
  Html5QrcodeSupportedFormats.ITF,
  Html5QrcodeSupportedFormats.QR_CODE,
];

export const CameraBarcodeScannerModal: React.FC<CameraBarcodeScannerModalProps> = ({
  isOpen,
  onClose,
  onBarcodeDetected,
}) => {
  const [facingMode, setFacingMode] = useState<'environment' | 'user'>('environment');
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [fileDecodeError, setFileDecodeError] = useState<string | null>(null);
  const [isStarting, setIsStarting] = useState(false);
  const [isDecodingFile, setIsDecodingFile] = useState(false);
  const [torchSupported, setTorchSupported] = useState(false);
  const [torchOn, setTorchOn] = useState(false);
  const [scannedCode, setScannedCode] = useState<string | null>(null);

  const scannerRef = useRef<Html5Qrcode | null>(null);
  const barcodeFileInputRef = useRef<HTMLInputElement>(null);
  const readerElementId = 'safescan-camera-qr-reader';
  const fileDecoderElementId = 'safescan-barcode-file-decoder';

  const stopScanner = useCallback(async () => {
    if (scannerRef.current) {
      try {
        const state = scannerRef.current.getState();
        if (
          state === Html5QrcodeScannerState.SCANNING ||
          state === Html5QrcodeScannerState.PAUSED
        ) {
          await scannerRef.current.stop();
        }
      } catch (err) {
        console.warn('[SafeScan] Error stopping camera scanner:', err);
      }
      try {
        scannerRef.current.clear();
      } catch {
        // Ignore DOM cleanup edge errors
      }
      scannerRef.current = null;
    }
  }, []);

  const handleClose = useCallback(async () => {
    setTorchOn(false);
    setTorchSupported(false);
    await stopScanner();
    onClose();
  }, [stopScanner, onClose]);

  const emitDetectedBarcode = useCallback(
    async (rawCode: string) => {
      const cleanText = rawCode.trim();
      if (!cleanText) return;
      setScannedCode(cleanText);
      if (typeof navigator !== 'undefined' && 'vibrate' in navigator) {
        try {
          navigator.vibrate(80);
        } catch {
          // ignore
        }
      }
      await stopScanner();
      onClose();
      onBarcodeDetected(cleanText);
    },
    [stopScanner, onClose, onBarcodeDetected]
  );

  const startScanner = useCallback(async () => {
    if (!isOpen) return;
    setCameraError(null);
    setFileDecodeError(null);
    setIsStarting(true);
    setScannedCode(null);

    await stopScanner();

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setCameraError(
        'Camera API is not supported in this browser environment. You can upload a barcode photo below or enter the barcode manually.'
      );
      setIsStarting(false);
      return;
    }

    try {
      const html5QrCode = new Html5Qrcode(readerElementId, {
        formatsToSupport: SUPPORTED_FORMATS,
        verbose: false,
      });
      scannerRef.current = html5QrCode;

      await html5QrCode.start(
        { facingMode },
        {
          fps: 12,
          qrbox: { width: 260, height: 150 },
          aspectRatio: 1.333333,
        },
        (decodedText: string) => {
          emitDetectedBarcode(decodedText);
        },
        () => {
          // Frame decode misses are normal while seeking focus
        }
      );

      // Detect torch support if browser/device exposes track capabilities
      try {
        const capabilities = html5QrCode.getRunningTrackCapabilities() as MediaTrackCapabilities & {
          torch?: boolean;
        };
        if (capabilities && capabilities.torch) {
          setTorchSupported(true);
        }
      } catch {
        setTorchSupported(false);
      }
    } catch (err: unknown) {
      console.warn('[SafeScan] Camera start failure:', err);
      const errString = String(err);
      if (errString.includes('NotAllowedError') || errString.includes('Permission denied')) {
        setCameraError(
          'Camera permission was denied. Please allow camera access in browser settings or decode a barcode photo below.'
        );
      } else if (errString.includes('NotFoundError') || errString.includes('DevicesNotFoundError')) {
        setCameraError(
          'No camera device was detected. You can upload a barcode image below or type the barcode manually.'
        );
      } else {
        setCameraError(
          'Unable to start live camera feed. Please check permissions or upload a barcode image below.'
        );
      }
    } finally {
      setIsStarting(false);
    }
  }, [isOpen, facingMode, stopScanner, emitDetectedBarcode]);

  useEffect(() => {
    if (!isOpen) return;

    const timer = setTimeout(() => {
      void startScanner();
    }, 80);
    return () => {
      clearTimeout(timer);
      void stopScanner();
    };
  }, [isOpen, startScanner, stopScanner]);

  const toggleFacingMode = () => {
    setFacingMode((prev) => (prev === 'environment' ? 'user' : 'environment'));
  };

  const toggleTorch = async () => {
    if (!scannerRef.current || !torchSupported) return;
    try {
      const nextState = !torchOn;
      await scannerRef.current.applyVideoConstraints({
        advanced: [{ torch: nextState } as MediaTrackConstraintSet],
      });
      setTorchOn(nextState);
    } catch (err) {
      console.warn('[SafeScan] Torch toggle failed:', err);
    }
  };

  const handleBarcodeImageUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setFileDecodeError(null);
    setIsDecodingFile(true);

    try {
      // Stop live stream temporarily if scanning before decoding file cleanly
      await stopScanner();
      const fileScanner = new Html5Qrcode(fileDecoderElementId, {
        formatsToSupport: SUPPORTED_FORMATS,
        verbose: false,
      });
      const decodedText = await fileScanner.scanFile(file, false);
      try {
        fileScanner.clear();
      } catch {
        // ignore
      }
      if (decodedText) {
        await emitDetectedBarcode(decodedText);
      } else {
        setFileDecodeError('No readable barcode found in the uploaded photo.');
      }
    } catch {
      setFileDecodeError(
        'Could not detect a clear barcode in this image. Ensure sharp focus and good lighting, or type the digits manually.'
      );
    } finally {
      setIsDecodingFile(false);
      if (barcodeFileInputRef.current) {
        barcodeFileInputRef.current.value = '';
      }
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-xs animate-in fade-in duration-200">
      <div
        className="bg-white w-full max-w-lg rounded-3xl shadow-2xl border border-neutral-200 overflow-hidden flex flex-col max-h-[92vh] animate-in zoom-in-95 duration-200"
        role="dialog"
        aria-modal="true"
        aria-labelledby="camera-modal-title"
      >
        {/* Hidden mount element for image-file barcode decoding */}
        <div id={fileDecoderElementId} className="hidden" />

        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-neutral-100 bg-[#F9FAF8]">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-[#27AE60]/10 text-[#1E8449] flex items-center justify-center">
              <Camera className="w-5 h-5 text-[#27AE60]" />
            </div>
            <div>
              <h2
                id="camera-modal-title"
                className="text-base font-extrabold text-neutral-900 leading-tight"
              >
                Scan Product Barcode
              </h2>
              <p className="text-xs text-neutral-500">
                Point rear camera at EAN/UPC barcode or upload a barcode photo
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            {torchSupported && !cameraError && (
              <button
                type="button"
                onClick={toggleTorch}
                className={`p-2 rounded-xl transition-colors ${
                  torchOn
                    ? 'bg-amber-100 text-amber-700'
                    : 'text-neutral-500 hover:text-neutral-900 hover:bg-neutral-100'
                }`}
                title="Toggle Flashlight / Torch"
              >
                <Flashlight className="w-4 h-4" />
              </button>
            )}

            <button
              type="button"
              onClick={toggleFacingMode}
              disabled={isStarting || !!cameraError}
              className="p-2 rounded-xl text-neutral-500 hover:text-neutral-900 hover:bg-neutral-100 transition-colors disabled:opacity-40"
              title="Switch Camera (Rear / Front)"
            >
              <SwitchCamera className="w-4 h-4" />
            </button>

            <button
              type="button"
              onClick={handleClose}
              className="p-2 rounded-xl text-neutral-400 hover:text-neutral-700 hover:bg-neutral-100 transition-colors"
              aria-label="Close barcode scanner"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Camera View Area */}
        <div className="p-6 space-y-4 overflow-y-auto">
          {cameraError ? (
            <div className="p-5 rounded-2xl bg-amber-50 border border-amber-200/80 text-amber-900 space-y-3">
              <div className="flex items-start gap-3">
                <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <h4 className="text-sm font-bold text-amber-900">Camera Unavailable</h4>
                  <p className="text-xs text-amber-800 leading-relaxed">{cameraError}</p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => startScanner()}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold bg-amber-600 hover:bg-amber-700 text-white shadow-2xs transition-all"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  <span>Retry Camera</span>
                </button>
                <button
                  type="button"
                  onClick={handleClose}
                  className="px-4 py-2 rounded-xl text-xs font-bold bg-white text-neutral-700 border border-amber-300 hover:bg-amber-100/50 transition-all"
                >
                  Type Manually
                </button>
              </div>
            </div>
          ) : (
            <div className="relative rounded-2xl overflow-hidden bg-neutral-900 aspect-4/3 flex items-center justify-center shadow-inner">
              <div id={readerElementId} className="w-full h-full" />

              {!scannedCode && !isStarting && (
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                  <div className="w-[260px] h-[150px] border-2 border-dashed border-[#2ECC71]/80 rounded-2xl relative shadow-[0_0_20px_rgba(46,204,113,0.3)]">
                    <div className="absolute left-2 right-2 h-0.5 bg-[#2ECC71] shadow-[0_0_8px_#2ECC71] animate-pulse top-1/2 -translate-y-1/2" />
                  </div>
                  <span className="mt-3 px-3 py-1 rounded-full text-[11px] font-bold bg-black/70 text-white backdrop-blur-xs">
                    Align barcode inside frame
                  </span>
                </div>
              )}

              {scannedCode && (
                <div className="absolute inset-0 bg-[#27AE60]/90 backdrop-blur-xs flex flex-col items-center justify-center text-white space-y-2 animate-in zoom-in-95">
                  <div className="w-12 h-12 rounded-full bg-white/20 flex items-center justify-center shadow-lg">
                    <BarcodeIcon className="w-6 h-6 text-white" />
                  </div>
                  <h3 className="text-base font-extrabold">Barcode Detected!</h3>
                  <p className="font-mono text-sm tracking-wider bg-black/30 px-3 py-1 rounded-lg">
                    {scannedCode}
                  </p>
                </div>
              )}

              {isStarting && (
                <div className="absolute inset-0 bg-neutral-900/90 flex flex-col items-center justify-center text-white space-y-2">
                  <RefreshCw className="w-6 h-6 animate-spin text-[#2ECC71]" />
                  <p className="text-xs font-semibold text-neutral-300">Initializing camera...</p>
                </div>
              )}
            </div>
          )}

          {/* File-upload barcode decode fallback */}
          <div className="p-3.5 rounded-2xl bg-[#F9FAF8] border border-neutral-200/80 space-y-2">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div>
                <p className="text-xs font-bold text-neutral-800">
                  Or decode barcode from an image file
                </p>
                <p className="text-[11px] text-neutral-500">
                  Supports PNG, JPG, WEBP photos containing EAN-13 / UPC barcodes
                </p>
              </div>
              <input
                ref={barcodeFileInputRef}
                type="file"
                accept="image/*"
                onChange={handleBarcodeImageUpload}
                className="hidden"
              />
              <button
                type="button"
                disabled={isDecodingFile}
                onClick={() => barcodeFileInputRef.current?.click()}
                className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-white hover:bg-emerald-50 text-[#1E8449] border border-emerald-300 shadow-2xs transition-all shrink-0 disabled:opacity-50"
              >
                {isDecodingFile ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>Decoding...</span>
                  </>
                ) : (
                  <>
                    <Upload className="w-3.5 h-3.5" />
                    <span>Upload Barcode Photo</span>
                  </>
                )}
              </button>
            </div>
            {fileDecodeError && (
              <p className="text-[11px] font-medium text-rose-600">{fileDecodeError}</p>
            )}
          </div>

          {/* Quick Simulation Barcodes */}
          <div className="pt-1 border-t border-neutral-100 space-y-2">
            <div className="flex items-center gap-1.5 text-xs font-bold text-neutral-500">
              <Sparkles className="w-3.5 h-3.5 text-[#27AE60]" />
              <span>Quick test barcodes:</span>
            </div>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <button
                type="button"
                onClick={() => emitDetectedBarcode('8901262010058')}
                className="px-3 py-2 rounded-xl bg-[#F9FAF8] border border-neutral-200 hover:border-emerald-300 text-left transition-all hover:bg-emerald-50/50"
              >
                <div className="font-bold text-neutral-800">Amul Taaza Milk</div>
                <div className="font-mono text-[10px] text-neutral-500">8901262010058</div>
              </button>

              <button
                type="button"
                onClick={() => emitDetectedBarcode('8901058852643')}
                className="px-3 py-2 rounded-xl bg-[#F9FAF8] border border-neutral-200 hover:border-amber-300 text-left transition-all hover:bg-amber-50/50"
              >
                <div className="font-bold text-neutral-800">Maggi Noodles</div>
                <div className="font-mono text-[10px] text-neutral-500">8901058852643</div>
              </button>

              <button
                type="button"
                onClick={() => emitDetectedBarcode('3017620422003')}
                className="px-3 py-2 rounded-xl bg-[#F9FAF8] border border-neutral-200 hover:border-amber-300 text-left transition-all hover:bg-amber-50/50"
              >
                <div className="font-bold text-neutral-800">Nutella (Live DB)</div>
                <div className="font-mono text-[10px] text-neutral-500">3017620422003</div>
              </button>

              <button
                type="button"
                onClick={() => emitDetectedBarcode('8904005928114')}
                className="px-3 py-2 rounded-xl bg-[#F9FAF8] border border-neutral-200 hover:border-rose-300 text-left transition-all hover:bg-rose-50/50"
              >
                <div className="font-bold text-neutral-800">Herbal Silk Shampoo</div>
                <div className="font-mono text-[10px] text-neutral-500">8904005928114</div>
              </button>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="px-6 py-3.5 bg-[#F9FAF8] border-t border-neutral-100 flex items-center justify-between text-xs text-neutral-500">
          <span>Supports EAN-13, EAN-8, UPC, Code 128, QR</span>
          <button
            type="button"
            onClick={handleClose}
            className="px-4 py-1.5 rounded-lg font-bold text-neutral-700 hover:bg-neutral-200/60 transition-colors"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
};
