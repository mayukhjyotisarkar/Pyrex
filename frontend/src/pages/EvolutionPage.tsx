import { motion } from 'framer-motion';
import {
  Award,
  Check,
  History,
  Lock,
  Shield,
  Shirt,
  Sparkles,
  Swords,
  Zap,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { CharacterArt } from '../components/CharacterArt';
import { PixelHourglassLoader, RetroCoinAnimation } from '../components/LottieWidgets';
import { SpiritualMascot } from '../components/MascotStages';
import { useAuth } from '../context/useAuth';
import { useMascot } from '../context/useMascot';
import { useTheme } from '../context/useTheme';
import { resolveReadableAccent } from '../utils/themeColors';
import { fetchProgression, toggleCosmeticEquip } from '../services/api';
import type { ProgressionResponse } from '../types/pyrex';

export function EvolutionPage() {
  const { isAuthenticated, isLoading, setUserProfile } = useAuth();
  const { triggerCelebrate } = useMascot();
  const { isLight } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();

  const [data, setData] = useState<ProgressionResponse | null>(null);
  const [previewStage, setPreviewStage] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [equippingId, setEquippingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      navigate('/login', { replace: true });
    }
  }, [isAuthenticated, isLoading, navigate]);

  useEffect(() => {
    if (!isAuthenticated) return;
    let active = true;
    fetchProgression()
      .then((res) => {
        if (!active) return;
        setData(res);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Unable to load evolution chamber.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [isAuthenticated]);

  useEffect(() => {
    if (location.pathname !== '/shop' || loading || !data) return;
    window.requestAnimationFrame(() => {
      document.getElementById('wardrobe-shop')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  }, [data, loading, location.pathname]);

  const handleToggleCosmetic = async (cosmeticId: string, currentlyEquipped: boolean) => {
    setEquippingId(cosmeticId);
    try {
      const updatedUser = await toggleCosmeticEquip(cosmeticId, !currentlyEquipped);
      setUserProfile(updatedUser);
      const refreshed = await fetchProgression();
      setData(refreshed);
      if (!currentlyEquipped) triggerCelebrate();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update cosmetic.');
    } finally {
      setEquippingId(null);
    }
  };

  if (isLoading || loading) {
    return (
      <div className="bg-pixel-grid flex min-h-[80vh] items-center justify-center bg-[#0B101E]">
        <PixelHourglassLoader size={56} label="Entering Evolution Chamber..." />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="bg-pixel-grid flex min-h-[75vh] items-center justify-center bg-[#0B101E] px-4">
        <div className="max-w-md rounded-3xl border-2 border-rose-500/40 bg-[#131F24] p-8 text-center">
          <p className="font-silkscreen text-lg text-white">Evolution Chamber Offline</p>
          <p className="mt-2 text-sm text-slate-300">{error ?? 'Missing progression data.'}</p>
          <Link
            to="/dashboard"
            className="btn-3d mt-5 inline-block rounded-2xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-6 py-2.5 text-xs font-black uppercase text-[#0B101E]"
          >
            Back to Dashboard
          </Link>
        </div>
      </div>
    );
  }

  const displayedStage = previewStage ?? data.current_evolution_stage;
  const charInfo = data.character_info;
  const displayedStageMeta =
    charInfo.stages.find((s) => s.stage === displayedStage) ?? charInfo.stages[0];

  return (
    <div className="bg-pixel-grid min-h-screen bg-[#0B101E] pb-20 pt-8 text-slate-100">
      <div className="mx-auto max-w-6xl space-y-10 px-4 sm:px-6">
        {/* Page Header */}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <span className="font-pixel text-[10px] uppercase tracking-widest text-[#FF9600]">
              Character &amp; Spirit Progression
            </span>
            <h1 className="font-silkscreen mt-2 text-3xl font-bold text-white">
              Evolution Chamber
            </h1>
            <p className="mt-1 text-sm font-semibold text-slate-300">
              Your XP evolves both your RPG hero and Pip the penguin companion—and unlocks outfits
              &amp; gadgets from Arena Events.
            </p>
          </div>
          <Link
            to="/character-select"
            className="btn-3d inline-flex items-center gap-2 rounded-2xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-4 py-2.5 text-xs font-black uppercase text-slate-200 hover:border-slate-400 active:border-b-2"
          >
            <Shield className="h-4 w-4 text-[#1CB0F6]" />
            Switch Class
          </Link>
        </div>

        {/* 1. Character Evolution Chamber */}
        <section
          className="rounded-3xl border-2 bg-[#131F24] p-6 shadow-2xl sm:p-8"
          style={{ borderColor: `${charInfo.theme_color}88` }}
        >
          <div className="grid items-center gap-8 lg:grid-cols-12">
            {/* Left Showcase Portrait */}
            <div className="flex flex-col items-center lg:col-span-5">
              <motion.div
                key={`${charInfo.id}-${displayedStage}-${data.user.equipped_cosmetics.join(',')}`}
                initial={{ opacity: 0.7, scale: 0.95 }}
                animate={{ opacity: 1, scale: 1 }}
                className="relative flex h-56 w-56 items-center justify-center rounded-3xl border-2 bg-[#0B101E]"
                style={{
                  borderColor: charInfo.theme_color,
                  boxShadow: `0 0 48px ${charInfo.theme_color}30`,
                }}
              >
                <CharacterArt
                  characterClass={charInfo.id}
                  stage={displayedStage}
                  equippedCosmetics={data.user.equipped_cosmetics}
                  size={200}
                />
                {displayedStage > data.current_evolution_stage && (
                  <span className="absolute top-3 right-3 inline-flex items-center gap-1 rounded-lg border border-slate-600 bg-[#0B101E]/90 px-2 py-1 text-[10px] font-black uppercase text-slate-300">
                    <Lock className="h-3 w-3" />
                    Preview
                  </span>
                )}
              </motion.div>

              <p
                className="mt-4 font-pixel text-[10px] uppercase tracking-wider"
                style={{ color: resolveReadableAccent(charInfo.accent_color, isLight) }}
              >
                Stage {displayedStageMeta.stage} • {displayedStageMeta.aura}
              </p>
              <h2 className="font-silkscreen mt-1 text-2xl font-bold text-white">
                {displayedStageMeta.name}
              </h2>
              <p className="mt-1 text-xs font-bold text-slate-400">
                {charInfo.name} • Bonus: {displayedStageMeta.power_bonus}
              </p>
            </div>

            {/* Right XP Progress & 4-Stage Evolution Track */}
            <div className="space-y-6 lg:col-span-7">
              <div className="rounded-2xl border border-[#263640] bg-[#0B101E] p-5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-extrabold">
                  <span className="inline-flex items-center gap-1.5 text-[#FF9600]">
                    <RetroCoinAnimation size={20} />
                    Total Accumulated XP: {data.user.xp} XP
                  </span>
                  <span className="text-slate-300">
                    {data.next_evolution_xp !== null
                      ? `Next Evolution at ${data.next_evolution_xp} XP (${data.evolution_progress_pct}%)`
                      : 'Max Evolution Reached!'}
                  </span>
                </div>
                <div className="mt-3 h-3.5 w-full overflow-hidden rounded-full bg-[#1E293B]">
                  <div
                    className="h-full rounded-full transition-all duration-500"
                    style={{
                      width: `${Math.max(6, data.evolution_progress_pct)}%`,
                      backgroundColor: charInfo.theme_color,
                    }}
                  />
                </div>
              </div>

              <div>
                <p className="mb-3 font-silkscreen text-xs font-bold uppercase tracking-wider text-slate-400">
                  Evolution Stages (Click any stage to preview)
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  {charInfo.stages.map((st) => {
                    const unlocked = st.stage <= data.current_evolution_stage;
                    const active = st.stage === displayedStage;
                    return (
                      <button
                        key={st.stage}
                        type="button"
                        onClick={() => setPreviewStage(st.stage)}
                        className={`flex items-center justify-between rounded-2xl border-2 p-4 text-left transition-all ${
                          active
                            ? 'bg-[#1A2830]'
                            : unlocked
                              ? 'border-[#263640] bg-[#0B101E] hover:border-slate-500'
                              : 'border-[#1E293B] bg-[#0B101E]/60 opacity-75 hover:opacity-100'
                        }`}
                        style={active ? { borderColor: charInfo.theme_color } : undefined}
                      >
                        <div>
                          <span className="font-pixel text-[9px] uppercase text-slate-400">
                            Stage {st.stage} • {st.min_xp} XP
                          </span>
                          <p className="font-silkscreen mt-1 text-sm font-bold text-white">
                            {st.name}
                          </p>
                          <p className="mt-0.5 text-xs text-slate-400">{st.power_bonus}</p>
                        </div>
                        {unlocked ? (
                          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#58CC02] text-[#0B101E]">
                            <Check className="h-4 w-4 stroke-[3]" />
                          </span>
                        ) : (
                          <Lock className="h-5 w-5 shrink-0 text-slate-500" />
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 2. Wardrobe & Gadgets Locker */}
        <section id="wardrobe-shop" className="scroll-mt-24 rounded-3xl border-2 border-[#263640] bg-[#131F24] p-6 shadow-xl sm:p-8">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
            <div>
              <span className="inline-flex items-center gap-1.5 font-pixel text-[10px] uppercase tracking-wider text-[#1CB0F6]">
                <Shirt className="h-3.5 w-3.5" />
                Wardrobe &amp; Gadgets
              </span>
              <h2 className="font-silkscreen mt-1 text-xl font-bold text-white">
                Style Your Character
              </h2>
            </div>
            <Link
              to="/events"
              className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-4 py-2 text-xs font-black uppercase text-[#0B101E] active:border-b-0"
            >
              <Swords className="h-3.5 w-3.5" />
              Win Gear in Events
            </Link>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {data.cosmetics.map((item) => (
              <div
                key={item.id}
                className={`flex flex-col justify-between rounded-2xl border-2 p-4 ${
                  item.equipped
                    ? 'border-[#58CC02] bg-[#142619]'
                    : item.unlocked
                      ? 'border-[#334155] bg-[#0B101E]'
                      : 'border-[#1E293B] bg-[#0B101E]/60 opacity-75'
                }`}
              >
                <div>
                  <div className="flex items-center justify-between">
                    <span
                      className="inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[10px] font-black uppercase text-white"
                      style={{
                        borderColor: item.color,
                        backgroundColor: isLight ? '#F8FAFC' : '#131F24',
                      }}
                    >
                      <span
                        aria-hidden="true"
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: item.color }}
                      />
                      {item.slot}
                    </span>
                    <span className="text-[10px] font-bold uppercase text-slate-400">
                      {item.rarity}
                    </span>
                  </div>
                  <h3 className="font-silkscreen mt-3 text-sm font-bold text-white">{item.name}</h3>
                  <p className="mt-1 text-xs leading-relaxed text-slate-400">{item.description}</p>
                </div>

                <div className="mt-4">
                  {item.unlocked ? (
                    <button
                      type="button"
                      disabled={equippingId !== null}
                      onClick={() => void handleToggleCosmetic(item.id, item.equipped)}
                      className={`btn-3d w-full rounded-xl border-b-4 px-3 py-2 text-xs font-black uppercase active:border-b-0 ${
                        item.equipped
                          ? 'border-[#37464F] bg-[#202F36] text-slate-200'
                          : 'border-[#46A302] bg-[#58CC02] text-[#0B101E]'
                      }`}
                    >
                      {equippingId === item.id
                        ? 'Updating...'
                        : item.equipped
                          ? 'Unequip'
                          : 'Equip'}
                    </button>
                  ) : (
                    <p className="inline-flex items-center gap-1 text-[11px] font-bold text-slate-300">
                      <Lock className="h-3 w-3" />
                      {item.source}
                    </p>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* 3. Spiritual Mascot Restoration Lore (Pip's 4 Evolution Stages) */}
        <section className="rounded-3xl border-2 border-[#263640] bg-[#131F24] p-6 shadow-xl sm:p-8">
          <div className="mb-6">
            <span className="inline-flex items-center gap-1.5 font-pixel text-[10px] uppercase tracking-wider text-[#FF9600]">
              <Zap className="h-3.5 w-3.5" />
              Mascot Storyline &amp; Evolution
            </span>
            <h2 className="font-silkscreen mt-1 text-2xl font-bold text-white">
              Restoring Pip&apos;s Lost Spiritual Powers
            </h2>
            <p className="mt-1.5 max-w-3xl text-sm font-semibold text-slate-300">
              Pip is a chubby spiritual owl who sacrificed its ancient Interpreter energy to save
              you from the Syntax Blight. Every XP milestone restores another piece of its power!
            </p>
          </div>

          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            {data.mascot_stages.map((ms) => {
              const unlocked = ms.stage <= data.mascot_current.stage;
              const isCurrent = ms.stage === data.mascot_current.stage;
              return (
                <div
                  key={ms.stage}
                  className={`flex flex-col items-center rounded-2xl border-2 p-5 text-center ${
                    isCurrent
                      ? 'border-[#FF9600] bg-[#1B2228] shadow-lg'
                      : unlocked
                        ? 'border-[#58CC02]/50 bg-[#0B101E]'
                        : 'border-[#1E293B] bg-[#0B101E]/60 opacity-70'
                  }`}
                >
                  <SpiritualMascot stage={ms.stage} size={92} />
                  <span className="mt-3 font-vt text-lg leading-none tracking-wide uppercase text-[#1CB0F6]">
                    Stage {ms.stage} • {ms.power_pct}% Power
                  </span>
                  <h3 className="font-silkscreen mt-1 text-base font-bold text-white">{ms.name}</h3>
                  <p className="mt-1 text-[11px] font-extrabold text-[#FF9600]">
                    {ms.min_xp} XP • {ms.restored_ability}
                  </p>
                  <p className="mt-2.5 text-xs leading-relaxed text-slate-300">{ms.story}</p>
                </div>
              );
            })}
          </div>
        </section>

        {/* 4. Achievements & Recent XP Transactions */}
        <div className="grid gap-6 lg:grid-cols-12">
          <section className="rounded-3xl border-2 border-[#263640] bg-[#131F24] p-6 lg:col-span-7">
            <h2 className="font-silkscreen mb-4 flex items-center gap-2 text-lg font-bold text-white">
              <Award className="h-5 w-5 text-[#FF9600]" />
              Achievements{' '}
              <span className="font-vt text-2xl leading-none tracking-wide">
                ({data.achievements.filter((a) => a.unlocked).length}/{data.achievements.length})
              </span>
            </h2>
            <div className="grid gap-3 sm:grid-cols-2">
              {data.achievements.map((ach) => (
                <div
                  key={ach.id}
                  className={`flex items-start gap-3 rounded-2xl border p-3.5 ${
                    ach.unlocked
                      ? 'border-[#FF9600]/40 bg-[#0B101E]'
                      : 'border-[#1E293B] bg-[#0B101E]/50 opacity-55'
                  }`}
                >
                  <div
                    className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
                      ach.unlocked
                        ? 'bg-[#FF9600]/20 text-[#FF9600]'
                        : 'bg-slate-800 text-slate-500'
                    }`}
                  >
                    {ach.unlocked ? (
                      <Sparkles className="h-4 w-4" />
                    ) : (
                      <Lock className="h-4 w-4" />
                    )}
                  </div>
                  <div>
                    <p className="text-xs font-extrabold text-white">{ach.title}</p>
                    <p className="mt-0.5 text-[11px] text-slate-400">{ach.description}</p>
                  </div>
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-3xl border-2 border-[#263640] bg-[#131F24] p-6 lg:col-span-5">
            <h2 className="font-silkscreen mb-4 flex items-center gap-2 text-lg font-bold text-white">
              <History className="h-5 w-5 text-[#1CB0F6]" />
              Recent XP Ledger
            </h2>
            {data.recent_xp.length === 0 ? (
              <p className="text-sm text-slate-400">
                Complete lessons, trials, or arena events to record XP transactions.
              </p>
            ) : (
              <ul className="space-y-2.5">
                {data.recent_xp.map((tx) => (
                  <li
                    key={tx.id}
                    className="flex items-center justify-between gap-3 rounded-xl border border-[#263640] bg-[#0B101E] px-3.5 py-2.5"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-xs font-bold text-white">{tx.description}</p>
                      <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] font-bold uppercase text-slate-400">
                        <span>{tx.source.replace(/_/g, ' ')}</span>
                        {tx.counts_for_weekly === false && (
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[9px] text-slate-300">
                            All-Time Only
                          </span>
                        )}
                        {typeof tx.multiplier === 'number' && tx.multiplier < 1 && (
                          <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[9px] text-amber-200">
                            {Math.round(tx.multiplier * 100)}% XP
                          </span>
                        )}
                      </p>
                    </div>
                    <span className="shrink-0 font-vt text-lg leading-none tracking-wide text-[#58CC02]">
                      +{tx.amount} XP
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
