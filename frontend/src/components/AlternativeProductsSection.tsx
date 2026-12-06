import React from 'react';
import { type AlternativeProduct, RATING_COLORS } from '../types/api';
import { Sparkles, ArrowRight, Check } from 'lucide-react';

interface AlternativeProductsSectionProps {
  alternatives: AlternativeProduct[];
  category?: 'food' | 'cosmetic';
  status?: 'ok' | 'insufficient_data' | 'none_found';
  reason?: string;
}

export const AlternativeProductsSection: React.FC<AlternativeProductsSectionProps> = ({
  alternatives,
  category = 'food',
  status = 'insufficient_data',
  reason,
}) => {
  if (!alternatives || alternatives.length === 0) {
    return <div className="rounded-2xl border border-neutral-200 bg-neutral-50 p-4 text-sm text-neutral-700"><strong>{status === 'none_found' ? 'No alternatives found' : 'Insufficient data for alternatives'}</strong>{reason && <p className="mt-1 text-xs">{reason}</p>}</div>;
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-bold text-neutral-900 tracking-tight flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-[#27AE60]" />
            <span>Healthier &amp; Cleaner Alternatives</span>
          </h3>
          <p className="text-xs text-neutral-500 mt-0.5">
            Better evaluated {category === 'food' ? 'nutritional' : 'toxicological'} alternatives
            with transparent packaging.
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {alternatives.map((alt) => {
          const scoreColor = alt.ratingTier ? RATING_COLORS[alt.ratingTier] : '#9CA3AF';

          return (
            <div
              key={alt.id}
              className="group p-4 rounded-2xl bg-[#F9FAF8] border border-neutral-200/80 hover:border-emerald-300 hover:shadow-md transition-all flex flex-col justify-between"
            >
              <div>
                <div className="flex items-start justify-between gap-3 mb-3">
                  <div className="flex items-center gap-3">
                    {alt.imageUrl && (
                      <img
                        src={alt.imageUrl}
                        alt={alt.name}
                        className="w-14 h-14 object-cover rounded-xl border border-neutral-200 shrink-0"
                      />
                    )}
                    <div>
                      <span className="text-[11px] font-bold uppercase tracking-wider text-neutral-400">
                        {alt.brand}
                      </span>
                      <h4 className="text-sm font-bold text-neutral-900 leading-snug group-hover:text-[#1E8449] transition-colors">
                        {alt.name}
                      </h4>
                      {(alt.mrp || alt.netQuantity) && (
                        <div className="flex items-center gap-2 text-xs text-neutral-500 mt-0.5">
                          {alt.mrp && <span className="font-semibold text-neutral-800">{alt.mrp}</span>}
                          {alt.mrp && alt.netQuantity && <span>•</span>}
                          {alt.netQuantity && <span>{alt.netQuantity}</span>}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Yuka-style Score Pill */}
                  <div
                    className="flex flex-col items-center justify-center px-2.5 py-1.5 rounded-xl border shrink-0 text-white font-black text-xs shadow-2xs"
                    style={{
                      backgroundColor: scoreColor,
                      borderColor: scoreColor,
                    }}
                  >
                    <span>{alt.score ?? '—'}</span>
                    <span className="text-[9px] font-medium opacity-90 leading-none">{alt.score === null ? 'No score' : '/ 100'}</span>
                  </div>
                </div>
                {((alt.whyBetter?.length ?? 0) > 0 || (alt.tradeOffs?.length ?? 0) > 0 || (alt.unverifiedFields?.length ?? 0) > 0 || alt.pricePerUnit != null) && <div className="mt-3 space-y-1 text-xs text-neutral-600">
                  {(alt.whyBetter ?? []).map((item) => <p key={`why-${item}`}>Why better: {item}</p>)}
                  {(alt.tradeOffs ?? []).map((item) => <p key={`trade-${item}`}>Trade-off: {item}</p>)}
                  {(alt.unverifiedFields ?? []).length > 0 && <p>Unverified: {alt.unverifiedFields?.join(', ')}</p>}
                  {alt.pricePerUnit != null && <p>Price per unit: {alt.pricePerUnit} {alt.priceUnit ?? ''}</p>}
                  {alt.subCategory && <p>Sub-category: {alt.subCategory}</p>}
                  {alt.dataSource && <p>Source: {alt.dataSource}</p>}
                  {alt.complianceStatus && <p>Compliance: {alt.complianceStatus.replace('_', ' ')}</p>}
                </div>}

                {/* Highlight Reason Badge */}
                <div className="p-2.5 rounded-xl bg-white border border-neutral-200/70 text-xs text-neutral-700 leading-relaxed flex items-start gap-2">
                  <div className="w-4 h-4 rounded-full bg-emerald-100 text-[#1E8449] flex items-center justify-center shrink-0 mt-0.5">
                    <Check className="w-3 h-3 stroke-[3]" />
                  </div>
                  <span className="font-medium">{alt.highlightReason}</span>
                </div>
              </div>

              <div className="mt-4 pt-3 border-t border-neutral-200/60 flex items-center justify-between text-xs">
                <span className="text-emerald-700 font-semibold flex items-center gap-1">
                  <span className="w-1.5 h-1.5 rounded-full bg-[#27AE60]" />
                  Verified Safe Alternative
                </span>
                <span className="text-[#1E8449] font-bold inline-flex items-center gap-1 group-hover:translate-x-1 transition-transform">
                  Inspect Pack <ArrowRight className="w-3 h-3" />
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export default AlternativeProductsSection;
