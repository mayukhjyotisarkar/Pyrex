import { motion } from 'framer-motion';
import {
  Award,
  BookOpen,
  Compass,
  Flame,
  Lock,
  Play,
  Shield,
  Sparkles,
  Swords,
  Terminal,
  Trophy,
  Unlock,
  Users,
  Zap,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CharacterArt } from '../components/CharacterArt';
import { RetroCoinAnimation, SlitheringLoaderBar } from '../components/LottieWidgets';
import { SpiritualMascot } from '../components/MascotStages';
import { OwlMascot } from '../components/OwlMascot';
import { ChapterPixelArt, PixelHeroLandscape, PixelTownBanner } from '../components/PixelArt';
import { CloudHorizonBank } from '../components/PixelCloudDecor';
import { PythonCodeEditor } from '../components/PythonCodeEditor';
import { RiveMascot } from '../components/RiveMascot';
import { SnakeHeroGame } from '../components/SnakeHeroGame';
import { useAuth } from '../context/useAuth';
import { useMascot } from '../context/useMascot';
import { useTheme } from '../context/useTheme';
import { runPythonCode } from '../services/api';

const CURRENT_YEAR = new Date().getFullYear();

const OWL_QUOTES = [
  'Save the world, adventurer! My spiritual powers faded shielding you—master Python to rekindle my astral spark!',
  'Every cleared quest evolves both your RPG hero and my ancient Interpreter aura!',
  'Test your true Python strength in the timed Skill Trial and claim your starting realm.',
  'Race other learners in Events to win bonus XP, outfits, and rare gadgets!',
];

const HERO_CLASSES_PREVIEW = [
  { id: 'mage', name: 'Mage', role: 'Arcane Codemancer', color: '#C084FC', lightColor: '#5B21B6' },
  { id: 'swordmaster', name: 'Swordmaster', role: 'Blade of Logic', color: '#F87171', lightColor: '#991B1B' },
  { id: 'beast_tamer', name: 'Beast Tamer', role: 'Python Whisperer', color: '#4ADE80', lightColor: '#14532D' },
  { id: 'healer', name: 'Healer', role: 'Debugger Sage', color: '#22D3EE', lightColor: '#0C4A6E' },
  { id: 'wanderer', name: 'Wanderer', role: 'Char for All', color: '#FF9600', lightColor: '#7C2D12' },
];

const CHAPTER_PREVIEWS = [
  {
    chapter: 1,
    title: 'Level 1: Python Fundamentals',
    subtitle: 'Intro, Variables, Operators & Conditionals',
    difficulty: 'Beginner',
    xp: 130,
    badge: 'Fundamentals Star',
    color: '#FF9600',
    unlocked: true,
  },
  {
    chapter: 2,
    title: 'Level 2: Control Flow',
    subtitle: 'Loops, Nested Loops, Break/Continue & Patterns',
    difficulty: 'Beginner+',
    xp: 165,
    badge: 'Flow Sovereign',
    color: '#1CB0F6',
    unlocked: false,
  },
  {
    chapter: 3,
    title: 'Level 3: Data Structures',
    subtitle: 'Lists, Tuples, Dictionaries & Sets',
    difficulty: 'Intermediate',
    xp: 195,
    badge: 'Vault Architect',
    color: '#58CC02',
    unlocked: false,
  },
  {
    chapter: 4,
    title: 'Level 4: Functions & OOP',
    subtitle: 'Functions, Recursion, Classes & Inheritance',
    difficulty: 'Advanced',
    xp: 240,
    badge: 'Grand Interpreter',
    color: '#A855F7',
    unlocked: false,
  },
];

export function LandingPage() {
  const navigate = useNavigate();
  const { isAuthenticated, user } = useAuth();
  const { isLight } = useTheme();
  const { setCurious, triggerCelebrate } = useMascot();
  const [quoteIdx, setQuoteIdx] = useState(0);
  const [demoCode, setDemoCode] = useState(
    'hero = "Pip"\nxp = 150\nprint(f"{hero} spirit power restored to {xp} XP!")\n'
  );
  const [demoOutput, setDemoOutput] = useState('Pip spirit power restored to 150 XP!');
  const [demoFeedback, setDemoFeedback] = useState(
    'Edit this Python spell and press Run Code to test live execution in our sandbox!'
  );
  const [isRunningDemo, setIsRunningDemo] = useState(false);

  useEffect(() => {
    return () => setCurious(false);
  }, [setCurious]);

  const handleRunDemo = async () => {
    setIsRunningDemo(true);
    try {
      const res = await runPythonCode(demoCode);
      if (res.success) {
        setDemoOutput(res.stdout || '(No output printed)');
        setDemoFeedback('Hoot-ray! Executed cleanly in our Python sandbox!');
        triggerCelebrate();
      } else {
        setDemoOutput(res.error || 'Error');
        setDemoFeedback('Ooh, check your syntax—even spiritual owls trip on missing quotes!');
      }
    } catch {
      const match = demoCode.match(/print\((["'])(.*?)\1\)/);
      setDemoOutput(match ? match[2] : 'Start the FastAPI backend on :8000 for live Python execution!');
      setDemoFeedback('Tip: Connect the FastAPI server for full sandboxed Python execution.');
    } finally {
      setIsRunningDemo(false);
    }
  };

  const adventureRoute = isAuthenticated
    ? !user?.character_class
      ? '/character-select'
      : !user?.assessment_completed
        ? '/assessment'
        : '/dashboard'
    : '/dashboard';

  return (
    <div className="min-h-screen bg-transparent text-slate-100">
      {/* 1. Split Hero Section */}
      <section className="relative overflow-hidden border-b-2 border-[#1E293B] pb-16 pt-10 sm:pb-20 sm:pt-14">
        <PixelHeroLandscape className="pointer-events-none absolute inset-0 h-full w-full opacity-90" />

        <div className="relative z-10 mx-auto max-w-6xl px-4 sm:px-6">
          <div className="grid items-center gap-10 lg:grid-cols-12">
            {/* Left Column: Branding, Mascot Callout & Primary CTAs */}
            <motion.div
              initial={{ opacity: 0, y: 18 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ type: 'spring', stiffness: 220, damping: 22 }}
              className="text-center lg:col-span-6 lg:text-left"
            >
              <div className="mb-5 inline-flex items-center gap-2 rounded-full border-2 border-[#FF9600]/45 bg-[#131F24]/90 px-4 py-1.5 font-pixel text-[10px] uppercase tracking-widest text-[#FF9600] shadow-lg">
                <Sparkles className="h-3.5 w-3.5" />
                Trial Begins Now!! • Python RPG
              </div>

              <h1 className="hero-title-shadow font-pixel text-3xl leading-relaxed sm:text-5xl lg:leading-snug">
                {['Start', 'Your', 'Python', 'Adventure'].map((word, wIdx) => {
                  const palette = [
                    { dark: '#FFB5C8', light: '#9D174D' }, // pink
                    { dark: '#FFD6A5', light: '#8A3509' }, // peach / amber
                    { dark: '#FDFFB6', light: '#713F12' }, // yellow / gold
                    { dark: '#CAFFBF', light: '#14532D' }, // mint / green
                    { dark: '#A0C4FF', light: '#1E3A8A' }, // sky / blue
                    { dark: '#BDB2FF', light: '#4C1D95' }, // lavender / purple
                  ];
                  return (
                    <span key={word} className="mr-3 inline-block whitespace-nowrap last:mr-0">
                      {Array.from(word).map((char, cIdx) => {
                        const idx = wIdx * 7 + cIdx;
                        const shade = palette[idx % palette.length];
                        return (
                          <span
                            key={`${word}-${cIdx}`}
                            className={`pastel-letter pastel-drift-${idx % 4}`}
                            style={
                              {
                                '--letter-dark': shade.dark,
                                '--letter-light': shade.light,
                                animationDelay: `${((idx * 0.37) % 1.8).toFixed(2)}s`,
                              } as React.CSSProperties
                            }
                          >
                            {char}
                          </span>
                        );
                      })}
                    </span>
                  );
                })}
              </h1>

              <p className="mx-auto mt-4 max-w-xl text-base font-semibold text-slate-200 sm:text-lg lg:mx-0">
                Choose your RPG class, prove your skill in a timed trial, clear Star Milestones,
                evolve your hero &amp; spiritual mascot, and climb live Arena Leaderboards.
              </p>

              {/* Prominent Spiritual Mascot + Storyline Bubble */}
              <div className="mx-auto mt-6 flex max-w-xl flex-col items-center gap-4 sm:flex-row lg:mx-0">
                <div className="shrink-0">
                  <RiveMascot size={92} />
                </div>
                <div className="relative rounded-2xl border-2 border-[#FF9600]/60 bg-[#131F24]/95 px-4 py-3.5 text-left shadow-2xl">
                  <span
                    aria-hidden="true"
                    className="absolute top-1/2 -left-2 hidden h-3.5 w-3.5 -translate-y-1/2 rotate-45 border-b-2 border-l-2 border-[#FF9600]/60 bg-[#131F24] sm:block"
                  />
                  <p className="font-pixel text-[9px] uppercase tracking-wider text-[#FF9600]">
                    Pip • Spiritual Mascot
                  </p>
                  <p className="mt-1 text-sm font-bold text-slate-100">
                    &ldquo;{OWL_QUOTES[quoteIdx]}&rdquo;
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setQuoteIdx((i) => (i + 1) % OWL_QUOTES.length);
                      triggerCelebrate();
                    }}
                    className="mt-1.5 text-xs font-extrabold uppercase tracking-wider text-[#1CB0F6] hover:underline"
                  >
                    Hear more lore →
                  </button>
                </div>
              </div>

              {/* Primary Arcade CTAs */}
              <div className="mt-8 flex flex-wrap items-center justify-center gap-4 lg:justify-start">
                <button
                  type="button"
                  onClick={() => {
                    triggerCelebrate();
                    navigate(adventureRoute);
                  }}
                  className="btn-3d inline-flex items-center gap-2.5 rounded-2xl border-b-4 border-[#CC7700] bg-[#FF9600] px-7 py-4 font-pixel text-xs uppercase tracking-wider text-[#0B101E] shadow-xl hover:brightness-105 active:border-b-0"
                >
                  <Compass className="h-5 w-5" />
                  Start Your Adventure
                </button>
                <Link
                  to={isAuthenticated ? '/evolution' : '/login?mode=signup'}
                  className="btn-3d inline-flex items-center gap-2 rounded-2xl border-2 border-[#37464F] border-b-4 bg-[#131F24] px-6 py-4 text-sm font-extrabold uppercase tracking-wider text-[#58CC02] hover:bg-[#1A2930] active:border-b-2"
                >
                  {isAuthenticated ? 'Evolution Chamber' : 'Create Hero Free'}
                </Link>
              </div>
            </motion.div>

            {/* Right Column: Live Playable Snake Hero Game */}
            <motion.div
              initial={{ opacity: 0, scale: 0.96, y: 16 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              transition={{ type: 'spring', stiffness: 200, damping: 20, delay: 0.08 }}
              className="lg:col-span-6"
            >
              <SnakeHeroGame />
            </motion.div>
          </div>
        </div>
      </section>

      {/* 2. Storyline & Mascot Awakening Arc */}
      <section className="relative border-b-2 border-[#1E293B] bg-[#0D1424] py-16">
        <CloudHorizonBank flip className="absolute inset-x-0 top-0 h-10 opacity-45" />
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="grid items-center gap-8 rounded-3xl border-2 border-[#263640] bg-[#131F24] p-6 sm:p-8 lg:grid-cols-12">
            <div className="lg:col-span-5">
              <span className="inline-flex items-center gap-1.5 font-pixel text-[10px] uppercase tracking-widest text-[#FF9600]">
                <Zap className="h-3.5 w-3.5" />
                The Storyline
              </span>
              <h2 className="font-silkscreen mt-2 text-2xl font-bold text-white sm:text-3xl">
                Save the Realm &amp; Restore Pip&apos;s Powers
              </h2>
              <p className="mt-3 text-sm font-semibold leading-relaxed text-slate-300">
                When the Syntax Blight corrupted the Realm of Pyrex, Pip—an ancient, chubby
                spiritual owl—spent almost all of its power to shield you. Every Python quest,
                timed trial, and arena battle you conquer earns XP that evolves your hero and
                gradually restores Pip from a Dimmed Spirit back into an Astral Sovereign.
              </p>
              <div className="mt-5 flex flex-wrap gap-3">
                <Link
                  to="/login?mode=signup"
                  className="btn-3d rounded-xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-4 py-2.5 text-xs font-black uppercase text-[#0B101E] active:border-b-0"
                >
                  Begin Your Trial
                </Link>
                <Link
                  to="/practice"
                  className="btn-3d rounded-xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-4 py-2.5 text-xs font-extrabold uppercase text-slate-200 active:border-b-2"
                >
                  Try Sandbox First
                </Link>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:col-span-7">
              {[
                { stage: 1, label: 'Dimmed Spirit', pct: '25%' },
                { stage: 2, label: 'Flickering Spark', pct: '50%' },
                { stage: 3, label: 'Runic Guardian', pct: '75%' },
                { stage: 4, label: 'Astral Sovereign', pct: '100%' },
              ].map((m) => (
                <div
                  key={m.stage}
                  className="flex flex-col items-center rounded-2xl border border-[#263640] bg-[#0B101E] p-3 text-center"
                >
                  <SpiritualMascot stage={m.stage} size={74} />
                  <span className="mt-2 font-pixel text-[8px] uppercase text-[#1CB0F6]">
                    Stage {m.stage}
                  </span>
                  <p className="mt-0.5 text-xs font-extrabold text-white">{m.label}</p>
                  <span className="mt-1 text-[10px] font-bold text-[#FF9600]">{m.pct} Power</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 3. Choose Your Class Preview */}
      <section className="border-b-2 border-[#1E293B] py-16">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="mb-8 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <div>
              <span className="inline-flex items-center gap-1.5 font-pixel text-[10px] uppercase tracking-widest text-[#A855F7]">
                <Shield className="h-3.5 w-3.5" />
                Hero Archetypes
              </span>
              <h2 className="font-silkscreen mt-2 text-2xl font-bold text-white sm:text-3xl">
                4 RPG Classes + Universal Wanderer
              </h2>
            </div>
            <Link
              to={isAuthenticated ? '/character-select' : '/login?mode=signup'}
              className="text-sm font-extrabold uppercase tracking-wider text-[#1CB0F6] hover:underline"
            >
              Choose Your Character →
            </Link>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {HERO_CLASSES_PREVIEW.map((hero) => (
              <Link
                key={hero.id}
                to={isAuthenticated ? '/character-select' : '/login?mode=signup'}
                onMouseEnter={() => setCurious(true)}
                onMouseLeave={() => setCurious(false)}
                className="btn-3d flex flex-col items-center rounded-2xl border-2 border-[#263640] border-b-4 bg-[#131F24] p-4 text-center transition-colors hover:border-slate-400 active:border-b-2"
              >
                <CharacterArt characterClass={hero.id} stage={3} size={86} />
                <h3 className="font-silkscreen mt-3 text-sm font-bold text-white">{hero.name}</h3>
                <p
                  className="mt-0.5 text-[11px] font-bold"
                  style={{ color: isLight ? hero.lightColor : hero.color }}
                >
                  {hero.role}
                </p>
              </Link>
            ))}
          </div>
        </div>
      </section>

      {/* 4. Interactive Feature Showcase: "Learn by Doing" */}
      <section className="bg-pixel-grid border-b-2 border-[#1E293B] py-16">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="mb-10 text-center">
            <span className="font-pixel text-xs uppercase tracking-widest text-[#1CB0F6]">
              Learn by Doing
            </span>
            <h2 className="font-silkscreen mt-3 text-2xl font-bold text-white sm:text-3xl">
              Write Real Python, Get Instant Feedback
            </h2>
          </div>

          <div className="grid items-center gap-8 lg:grid-cols-12">
            <div
              data-surface="dark-code"
              onMouseEnter={() => setCurious(true)}
              onMouseLeave={() => setCurious(false)}
              className="overflow-hidden rounded-2xl border-2 border-[#334155] bg-[#131F24] shadow-2xl lg:col-span-7"
            >
              <div className="flex items-center justify-between border-b-2 border-[#1E293B] bg-[#0F172A] px-4 py-3">
                <div className="flex items-center gap-2">
                  <span className="h-3 w-3 rounded-full bg-rose-500" />
                  <span className="h-3 w-3 rounded-full bg-amber-400" />
                  <span className="h-3 w-3 rounded-full bg-emerald-500" />
                  <span className="ml-2 font-code text-xs font-bold text-slate-400">
                    adventure.py
                  </span>
                </div>
                <button
                  type="button"
                  onClick={handleRunDemo}
                  disabled={isRunningDemo}
                  className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-b-4 border-[#46A302] bg-[#58CC02] px-4 py-1.5 text-xs font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 disabled:opacity-60 active:border-b-0"
                >
                  <Play className="h-3.5 w-3.5 fill-current" />
                  {isRunningDemo ? 'Running...' : 'Run Code'}
                </button>
              </div>
              <PythonCodeEditor
                id="hero-demo-editor"
                ariaLabel="Interactive Python demo editor"
                value={demoCode}
                onChange={setDemoCode}
                onRun={() => void handleRunDemo()}
                compact
                minHeight="135px"
                maxHeight="240px"
              />
              <div className="border-t-2 border-[#1E293B] bg-[#090D16] px-5 py-3.5">
                <div className="mb-1 flex items-center justify-between text-xs font-extrabold uppercase tracking-wider text-slate-400">
                  <span className="inline-flex items-center gap-2">
                    <Terminal className="h-3.5 w-3.5 text-[#FF9600]" />
                    Output
                  </span>
                  {isRunningDemo && <SlitheringLoaderBar width={110} />}
                </div>
                <pre className="font-code whitespace-pre-wrap text-sm text-white">{demoOutput}</pre>
              </div>
            </div>

            <div className="space-y-4 lg:col-span-5">
              <div className="rounded-3xl border-2 border-[#334155] bg-[#131F24] p-6 shadow-xl">
                <div className="flex items-start gap-4">
                  <OwlMascot size={74} mood="celebrating" className="shrink-0" />
                  <div>
                    <p className="font-silkscreen text-xs font-bold uppercase tracking-wider text-[#FF9600]">
                      Pyrex Mentor
                    </p>
                    <p className="mt-2 text-base font-bold text-slate-100">{demoFeedback}</p>
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <Link
                  to="/leaderboard"
                  className="rounded-2xl border-2 border-[#263640] bg-[#131F24] p-4 transition-colors hover:border-[#FF9600]"
                >
                  <Trophy className="h-6 w-6 text-[#FF9600]" />
                  <h3 className="mt-2 font-bold text-white">Leaderboards</h3>
                  <p className="mt-1 text-xs text-slate-400">
                    Weekly &amp; All-Time rankings powered by live XP.
                  </p>
                </Link>
                <Link
                  to="/events"
                  className="rounded-2xl border-2 border-[#263640] bg-[#131F24] p-4 transition-colors hover:border-[#1CB0F6]"
                >
                  <Swords className="h-6 w-6 text-[#1CB0F6]" />
                  <h3 className="mt-2 font-bold text-white">Arena Events</h3>
                  <p className="mt-1 text-xs text-slate-400">
                    Timed Python competitions with clothes &amp; gadgets.
                  </p>
                </Link>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 5. 4-Level Python Progression Map Preview */}
      <section className="border-b-2 border-[#1E293B] py-16">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="mb-10 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <div>
              <span className="font-pixel text-xs uppercase tracking-widest text-[#FF9600]">
                The World Map
              </span>
              <h2 className="font-silkscreen mt-3 text-2xl font-bold text-white sm:text-3xl">
                4 Levels of Python Mastery
              </h2>
            </div>
            <Link
              to="/dashboard"
              className="text-sm font-extrabold uppercase tracking-wider text-[#1CB0F6] hover:underline"
            >
              Open Quest Map →
            </Link>
          </div>

          <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {CHAPTER_PREVIEWS.map((card) => (
              <Link
                key={card.chapter}
                to="/dashboard"
                onMouseEnter={() => setCurious(true)}
                onMouseLeave={() => setCurious(false)}
                className="btn-3d group flex h-full flex-col justify-between rounded-2xl border-2 border-[#2A3942] border-b-4 bg-[#131F24] p-4 transition-colors hover:border-[#1CB0F6] active:border-b-2"
              >
                <div>
                  <ChapterPixelArt chapter={card.chapter} color={card.color} />
                  <div className="mt-4 flex items-center justify-between gap-2">
                    <span className="rounded-lg border border-slate-700 bg-[#0B101E] px-2 py-0.5 text-[11px] font-extrabold text-slate-300">
                      {card.difficulty}
                    </span>
                    <span className="inline-flex items-center gap-1 font-silkscreen text-xs font-bold text-[#FF9600]">
                      <RetroCoinAnimation size={18} />+{card.xp} XP
                    </span>
                  </div>
                  <h3 className="font-silkscreen mt-3 text-base font-bold text-white group-hover:text-[#1CB0F6]">
                    {card.title}
                  </h3>
                  <p className="mt-1 text-xs font-semibold text-slate-400">{card.subtitle}</p>
                </div>

                <div className="mt-4 flex items-center justify-between border-t border-[#1E293B] pt-3 text-xs font-extrabold">
                  <span className="text-slate-300">★ {card.badge}</span>
                  {card.unlocked || isAuthenticated ? (
                    <span className="inline-flex items-center gap-1 text-[#58CC02]">
                      <Unlock className="h-3.5 w-3.5" />
                      Play
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-slate-400">
                      <Lock className="h-3.5 w-3.5" />
                      Trial
                    </span>
                  )}
                </div>
              </Link>
            ))}
          </div>

          <div className="mt-10 grid gap-4 sm:grid-cols-3">
            <div className="flex items-center gap-3 rounded-2xl border border-[#263640] bg-[#131F24] p-4">
              <Flame className="h-7 w-7 shrink-0 text-[#FF9600]" />
              <div>
                <p className="font-silkscreen text-sm font-bold text-white">730+ Quest XP</p>
                <p className="text-xs text-slate-400">Plus timed Skill Trial &amp; Arena bonuses</p>
              </div>
            </div>
            <div className="flex items-center gap-3 rounded-2xl border border-[#263640] bg-[#131F24] p-4">
              <Award className="h-7 w-7 shrink-0 text-[#1CB0F6]" />
              <div>
                <p className="font-silkscreen text-sm font-bold text-white">12 Achievements</p>
                <p className="text-xs text-slate-400">Track milestones, evolutions &amp; arena wins</p>
              </div>
            </div>
            <div className="flex items-center gap-3 rounded-2xl border border-[#263640] bg-[#131F24] p-4">
              <Users className="h-7 w-7 shrink-0 text-[#58CC02]" />
              <div>
                <p className="font-silkscreen text-sm font-bold text-white">Active Guild Hall</p>
                <p className="text-xs text-slate-400">Share strategies and compete weekly</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 6. Pixel-Town Banner + Footer */}
      <footer>
        <PixelTownBanner className="block w-full" />
        <div className="border-t-2 border-[#1E293B] bg-[#090D16] py-12">
          <div className="mx-auto grid max-w-6xl gap-8 px-4 sm:grid-cols-2 sm:px-6 lg:grid-cols-4">
            <div>
              <div className="flex items-center gap-2.5">
                <OwlMascot size={36} mood="happy" />
                <span className="font-silkscreen text-lg font-bold text-white">Pyrex</span>
              </div>
              <p className="mt-3 text-xs font-semibold leading-relaxed text-slate-400">
                RPG-inspired Python adventures fused with tactile coding quests, character
                evolution, and live competitions.
              </p>
            </div>

            <div>
              <h3 className="font-silkscreen text-xs font-bold uppercase tracking-wider text-slate-300">
                Adventure
              </h3>
              <ul className="mt-3 space-y-2 text-sm font-semibold text-slate-400">
                <li>
                  <Link to="/dashboard" className="hover:text-[#FF9600]">
                    Quest Map &amp; Dashboard
                  </Link>
                </li>
                <li>
                  <Link to="/practice" className="hover:text-[#FF9600]">
                    Python Sandbox
                  </Link>
                </li>
                <li>
                  <Link to="/events" className="hover:text-[#FF9600]">
                    Arena Events
                  </Link>
                </li>
              </ul>
            </div>

            <div>
              <h3 className="font-silkscreen text-xs font-bold uppercase tracking-wider text-slate-300">
                Guild
              </h3>
              <ul className="mt-3 space-y-2 text-sm font-semibold text-slate-400">
                <li>
                  <Link to="/leaderboard" className="hover:text-[#1CB0F6]">
                    Leaderboard
                  </Link>
                </li>
                <li>
                  <Link to="/community" className="hover:text-[#1CB0F6]">
                    Community Hall
                  </Link>
                </li>
                <li>
                  <Link to="/login?mode=signup" className="hover:text-[#1CB0F6]">
                    Create Hero Account
                  </Link>
                </li>
              </ul>
            </div>

            <div>
              <h3 className="font-silkscreen text-xs font-bold uppercase tracking-wider text-slate-300">
                Links
              </h3>
              <div className="mt-3 flex items-center gap-3">
                <Link
                  to="/community"
                  aria-label="Pyrex Community"
                  className="rounded-xl border border-slate-700 bg-[#131F24] p-2.5 text-slate-300 hover:border-[#FF9600] hover:text-white"
                >
                  <BookOpen className="h-4 w-4" />
                </Link>
                <a
                  href="https://github.com/mayukhjyotisarkar/Pyrex"
                  target="_blank"
                  rel="noreferrer"
                  aria-label="GitHub Repository"
                  className="rounded-xl border border-slate-700 bg-[#131F24] p-2.5 text-slate-300 hover:border-[#1CB0F6] hover:text-white"
                >
                  <svg viewBox="0 0 24 24" className="h-4 w-4 fill-current" aria-hidden="true">
                    <path d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.53 1.032 1.53 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z" />
                  </svg>
                </a>
              </div>
            </div>
          </div>

          <div className="mx-auto mt-10 max-w-6xl border-t border-[#1E293B] px-4 pt-6 text-center text-xs font-semibold text-slate-500 sm:px-6">
            © {CURRENT_YEAR} Pyrex RPG Learning Platform. Built with React, FastAPI, and MongoDB.
          </div>
        </div>
      </footer>
    </div>
  );
}
