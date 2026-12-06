import React from 'react';
import type { LegalMetrology } from '../types/api';
import {
  ShieldCheck,
  AlertTriangle,
  IndianRupee,
  Scale,
  Calendar,
  Building2,
  PhoneCall,
  FileCheck2,
} from 'lucide-react';

interface LegalMetrologyCardProps {
  legalMetrology: LegalMetrology;
  category?: 'food' | 'cosmetic';
}

export const LegalMetrologyCard: React.FC<LegalMetrologyCardProps> = ({
  legalMetrology,
  category = 'food',
}) => {
  const status = legalMetrology.overallStatus ?? (legalMetrology.compliant ? 'compliant' : 'insufficient_data');
  const isCompliant = status === 'compliant';
  const isNonCompliant = status === 'non_compliant';
  const sourceTag = (field: string) => {
    const source = legalMetrology.fieldSources?.[field];
    return source ? <span className="ml-1 text-[9px] font-semibold text-amber-700">from {source}</span> : null;
  };

  return (
    <div
      className={`rounded-2xl border transition-all overflow-hidden ${
        isCompliant
          ? 'bg-[#F9FAF8] border-emerald-200/80 shadow-xs'
          : isNonCompliant ? 'bg-rose-50/40 border-rose-200/90 shadow-xs' : 'bg-amber-50/40 border-amber-200/90 shadow-xs'
      }`}
    >
      {/* Header Banner */}
      <div
        className={`px-5 py-4 border-b flex items-center justify-between ${
          isCompliant
            ? 'bg-emerald-50/70 border-emerald-100 text-emerald-900'
            : isNonCompliant ? 'bg-rose-100/60 border-rose-200 text-rose-950' : 'bg-amber-100/60 border-amber-200 text-amber-950'
        }`}
      >
        <div className="flex items-center gap-2.5">
          {isCompliant ? (
            <div className="w-8 h-8 rounded-xl bg-[#27AE60] text-white flex items-center justify-center shadow-xs">
              <ShieldCheck className="w-5 h-5" />
            </div>
          ) : isNonCompliant ? (
            <div className="w-8 h-8 rounded-xl bg-[#E74C3C] text-white flex items-center justify-center shadow-xs">
              <AlertTriangle className="w-5 h-5" />
            </div>
          ) : <div className="w-8 h-8 rounded-xl bg-amber-500 text-white flex items-center justify-center shadow-xs"><AlertTriangle className="w-5 h-5" /></div>}

          <div>
            <h3 className="text-sm font-bold tracking-tight">
              Legal Metrology &amp; PackCheck Inspection
            </h3>
            <p className="text-[11px] opacity-80 font-medium">
              Packaged Commodities Rules (PCR) 2011 &amp; {category === 'food' ? 'FSSAI' : 'BIS/CDSCO'}
            </p>
          </div>
        </div>

        <span
          className={`inline-flex items-center px-3 py-1 rounded-full text-xs font-bold tracking-wide ${
            isCompliant
              ? 'bg-[#27AE60] text-white shadow-2xs'
            : isNonCompliant ? 'bg-[#E74C3C] text-white shadow-2xs' : 'bg-amber-500 text-white shadow-2xs'
          }`}
        >
          {isCompliant ? 'Compliant' : isNonCompliant ? 'Non-Compliant' : 'Needs Verification'}
        </span>
      </div>

      <div className="p-5 space-y-4">
        {legalMetrology.productExpired && <div role="alert" className="rounded-xl border border-rose-300 bg-rose-50 p-3 text-sm font-semibold text-rose-900">Product expired. {legalMetrology.expiryWarning}</div>}
        {/* Missing Fields Warning Banner if Non-Compliant */}
        {status === 'insufficient_data' && <p className="text-xs font-semibold text-amber-800">Needs verification from a clear package photo.</p>}
        {((legalMetrology.missingRequiredFields?.length ?? 0) > 0 || (legalMetrology.failedFields?.length ?? 0) > 0) && (
          <div className={`p-3.5 rounded-xl text-xs ${isNonCompliant ? 'bg-rose-100/80 border border-rose-300/80 text-rose-900' : 'bg-amber-100/80 border border-amber-300/80 text-amber-950'}`}>
            <div className="flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
              <div>
                <span className="font-bold">{isNonCompliant ? 'Missing or failed mandatory declarations:' : 'Declarations requiring photo verification:'}</span>
                  <ul className={`list-disc list-inside mt-1 space-y-0.5 ${isNonCompliant ? 'text-rose-800' : 'text-amber-900'}`}>
                  {[...(legalMetrology.missingRequiredFields ?? legalMetrology.missingFields).map((f) => `Missing: ${f}`), ...(legalMetrology.failedFields ?? []).map((f) => `Failed: ${f}`)].map((field, idx) => (
                    <li key={idx} className="font-medium">
                      {field}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        )}

        {/* Key Pack Parameters Grid */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {/* MRP */}
          <div className="bg-white p-3 rounded-xl border border-neutral-200/70 shadow-2xs flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-emerald-50 text-[#1E8449] flex items-center justify-center shrink-0">
              <IndianRupee className="w-4 h-4" />
            </div>
            <div>
              <span className="text-[10px] uppercase font-bold text-neutral-400">
                Maximum Retail Price
              </span>
              <p className="text-sm font-bold text-neutral-900">
                {legalMetrology.mrp || 'Not Specified'}
                {sourceTag('mrp')}
              </p>
            </div>
          </div>

          {/* Net Quantity */}
          <div className="bg-white p-3 rounded-xl border border-neutral-200/70 shadow-2xs flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
              <Scale className="w-4 h-4" />
            </div>
            <div>
              <span className="text-[10px] uppercase font-bold text-neutral-400">
                Net Quantity
              </span>
              <p className="text-sm font-bold text-neutral-900">
                {legalMetrology.netQuantity || 'Missing'}
                {sourceTag('net_quantity')}
              </p>
            </div>
          </div>

          {/* Expiry Date */}
          <div
            className={`p-3 rounded-xl border shadow-2xs flex items-center gap-3 ${
              legalMetrology.expiryDate
                ? 'bg-white border-neutral-200/70'
                : 'bg-rose-50/80 border-rose-300'
            }`}
          >
            <div
              className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${
                legalMetrology.expiryDate
                  ? 'bg-amber-50 text-amber-700'
                  : 'bg-rose-100 text-rose-700'
              }`}
            >
              <Calendar className="w-4 h-4" />
            </div>
            <div>
              <span className="text-[10px] uppercase font-bold text-neutral-400">
                Expiry / Best Before
              </span>
              <p
                className={`text-sm font-bold ${
                  legalMetrology.expiryDate
                    ? 'text-neutral-900'
                    : 'text-rose-700'
                }`}
              >
                {legalMetrology.expiryDate || 'Not available'}
                {sourceTag('expiry_date')}
              </p>
            </div>
          </div>

          {/* Manufacturer Name */}
          <div className="sm:col-span-2 bg-white p-3 rounded-xl border border-neutral-200/70 shadow-2xs flex items-start gap-3">
            <div className="w-8 h-8 rounded-lg bg-purple-50 text-purple-600 flex items-center justify-center shrink-0 mt-0.5">
              <Building2 className="w-4 h-4" />
            </div>
            <div className="min-w-0 flex-1">
              <span className="text-[10px] uppercase font-bold text-neutral-400">
                Packaged &amp; Manufactured By
              </span>
              <p className="text-xs font-bold text-neutral-900 truncate">
                {legalMetrology.manufacturerName || 'Unknown Manufacturer'}
              </p>
              {legalMetrology.manufacturerAddress && (
                <p className="text-[11px] text-neutral-500 mt-0.5 line-clamp-1">
                  {legalMetrology.manufacturerAddress}
                </p>
              )}
            </div>
          </div>

          {/* License / Care Details */}
          <div className="bg-white p-3 rounded-xl border border-neutral-200/70 shadow-2xs flex items-start gap-3">
            <div className="w-8 h-8 rounded-lg bg-teal-50 text-teal-600 flex items-center justify-center shrink-0 mt-0.5">
              {legalMetrology.fssaiLicenseNumber ? (
                <FileCheck2 className="w-4 h-4" />
              ) : (
                <PhoneCall className="w-4 h-4" />
              )}
            </div>
            <div className="min-w-0">
              <span className="text-[10px] uppercase font-bold text-neutral-400">
                {legalMetrology.fssaiLicenseNumber
                  ? 'FSSAI License'
                  : 'Consumer Care'}
              </span>
              <p className="text-xs font-bold text-neutral-900 truncate">
                {legalMetrology.fssaiLicenseNumber ||
                  legalMetrology.consumerCareDetails?.split('|')[0] ||
                  'Available'}
              </p>
            </div>
          </div>
        </div>

        {/* Regulatory Auditor Note */}
        {legalMetrology.notes && (
          <div className="p-3 bg-white/80 rounded-xl border border-neutral-200/60 text-[11px] text-neutral-600 leading-relaxed">
            <span className="font-semibold text-neutral-800">Compliance Audit Summary: </span>
            {legalMetrology.notes}
          </div>
        )}
        {((legalMetrology.checks?.length ?? 0) > 0 || legalMetrology.isiBisNumber || legalMetrology.cdscoLicenseNumber || legalMetrology.vegNonVegMark) && <div className="space-y-2 text-xs">
          {(legalMetrology.checks ?? []).map((check) => <div key={check.clauseId} className="flex justify-between gap-3 rounded-lg border border-neutral-200 bg-white p-2"><span>{check.title}: {check.reason ?? 'No details available'}{check.confidence && ` · confidence ${check.confidence}`}{check.source && ` · source ${check.source}`}</span><strong className={check.checkStatus === 'pass' ? 'text-emerald-700' : check.checkStatus === 'fail' ? 'text-rose-700' : 'text-amber-700'}>{check.checkStatus ?? 'insufficient_data'}</strong></div>)}
          <p className="text-neutral-600">ISI/BIS: {legalMetrology.isiBisNumber ?? 'Not available'} · CDSCO: {legalMetrology.cdscoLicenseNumber ?? 'Not available'} · Veg/Non-veg: {legalMetrology.vegNonVegMark ?? 'Not available'}</p>
        </div>}
      </div>
    </div>
  );
};

export default LegalMetrologyCard;
