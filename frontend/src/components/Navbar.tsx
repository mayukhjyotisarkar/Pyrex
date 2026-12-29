import { ChevronDown, Flame, Heart, LogOut, Moon, Snowflake, Sun } from 'lucide-react';
import { useState } from 'react';
import { Link, NavLink, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/useAuth';
import { useTheme } from '../context/useTheme';
import { RiveMascot } from './RiveMascot';
import { StreakStatusDialog } from './StreakStatusDialog';

const NAV_ITEMS = [
  { to: '/dashboard', label: 'Lesson' },
  { to: '/evolution', label: 'Evolution' },
  { to: '/practice', label: 'Practice' },
  { to: '/leaderboard', label: 'Leaderboard' },
];
const MORE_ITEMS = [
  { to: '/events', label: 'Events' },
  { to: '/shop', label: 'Shop' },
  { to: '/community', label: 'Community' },
];

export function Navbar() {
  const { user, isAuthenticated, logout, lives } = useAuth();
  const { isLight, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const [moreOpen, setMoreOpen] = useState(false);
  const [streakDialogOpen, setStreakDialogOpen] = useState(false);

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `relative whitespace-nowrap rounded-xl px-2 py-1.5 text-[10px] font-extrabold uppercase tracking-wider transition-colors sm:px-3 sm:py-2 sm:text-xs ${
      isActive ? 'bg-[#1E293B]/80 text-[#FF9600]' : 'text-slate-300 hover:bg-[#1E293B]/50 hover:text-white'
    }`;
  const closeMenus = () => setMoreOpen(false);
  const signOut = () => { logout(); closeMenus(); navigate('/'); };

  return (
    <header className="sticky top-0 z-40 border-b-2 border-[#1E293B] bg-[#0B101E]/95 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-2 px-4 sm:px-6">
        <Link to="/" className="group flex shrink-0 items-center gap-2.5 rounded-xl pr-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#FF9600]">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl border-2 border-[#FF9600]/40 bg-[#131F24] transition-transform group-hover:scale-105"><RiveMascot size={36} interactive={false} /></div>
          <span className="font-silkscreen text-xl font-bold tracking-wider text-white">Pyrex</span>
        </Link>

        <nav aria-label="Primary navigation" className="hidden items-center gap-0.5 md:flex">
          {NAV_ITEMS.map((item) => <NavLink key={item.to} to={item.to} className={navLinkClass}>{item.label}</NavLink>)}
          <div className="relative">
            <button type="button" onClick={() => setMoreOpen((open) => !open)} aria-expanded={moreOpen} className={`flex items-center gap-1 whitespace-nowrap rounded-xl px-3 py-2 text-xs font-extrabold uppercase tracking-wider transition-colors ${moreOpen ? 'bg-[#1E293B]/80 text-[#FF9600]' : 'text-slate-300 hover:bg-[#1E293B]/50 hover:text-white'}`}>
              More <ChevronDown className={`h-3.5 w-3.5 transition-transform ${moreOpen ? 'rotate-180' : ''}`} />
            </button>
            {moreOpen && <div className="absolute right-0 top-full mt-2 flex min-w-44 flex-col rounded-2xl border border-slate-700 bg-[#0E1628] p-2 shadow-2xl">
              {isAuthenticated && <button type="button" onClick={signOut} className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs font-extrabold uppercase tracking-wider text-slate-300 hover:bg-[#1E293B] hover:text-white"><LogOut className="h-4 w-4" /> Logout</button>}
              {MORE_ITEMS.map((item) => <NavLink key={item.to} to={item.to} onClick={closeMenus} className={`${navLinkClass({ isActive: false })} block`}>{item.label}</NavLink>)}
              {!isAuthenticated && <Link to="/login" onClick={closeMenus} className="block rounded-xl px-3 py-2 text-xs font-extrabold uppercase tracking-wider text-slate-300 hover:bg-[#1E293B] hover:text-white">Sign In</Link>}
            </div>}
          </div>
        </nav>

        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
          <button type="button" onClick={toggleTheme} title={isLight ? 'Switch to Dark Mode' : 'Switch to Light Mode'} aria-label={isLight ? 'Switch to Dark Mode' : 'Switch to Light Mode'} className="btn-3d rounded-xl border-2 border-[#37464F] border-b-4 bg-[#131F24] p-2 text-slate-300 hover:text-white active:border-b-2">
            {isLight ? <Moon className="h-4 w-4 text-[#1CB0F6]" /> : <Sun className="h-4 w-4 text-[#FF9600]" />}
          </button>
          {isAuthenticated && user ? <>
            <button type="button" onClick={() => setStreakDialogOpen(true)} data-testid="navbar-streak-button" title="Open Daily Streak & Freeze Vault" aria-label={`Daily streak: ${user.streak} days. Open streak details`} className="flex items-center gap-1 rounded-xl border-2 border-[#37464F] bg-[#131F24] px-2.5 py-1.5 text-xs font-extrabold tabular-nums text-slate-300 transition-colors hover:border-[#FF9600] hover:text-white">
              {user.streak_status === 'freeze_protected' ? <Snowflake className="h-4 w-4 text-[#1CB0F6]" /> : <Flame className="streak-flame-glow h-4 w-4 fill-[#FF9600] text-[#FF4B1F]" />}<span>{user.streak}</span>
            </button>
            <Link to="/evolution" title="Total Experience Points & Evolution" className="hidden items-center gap-1 rounded-xl border-2 border-[#37464F] bg-[#131F24] px-2.5 py-1 font-sans text-xs font-extrabold tabular-nums text-[#1CB0F6] hover:border-[#1CB0F6] sm:flex"><img src="/xp-symbol.svg" alt="" aria-hidden="true" className="xp-symbol-glow h-5 w-5 shrink-0" /><span>{user.xp} XP</span></Link>
          </> : <Link to="/login" className="btn-3d inline-flex items-center justify-center rounded-2xl border-b-4 border-[#CC7700] bg-[#FF9600] px-3 py-2 text-xs font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 active:border-b-0">Sign In</Link>}
          <div title={`${lives} hearts remaining`} aria-label={`${lives} hearts remaining`} className="flex items-center gap-1 rounded-xl border-2 border-[#37464F] bg-[#131F24] px-2.5 py-1.5 text-xs font-extrabold tabular-nums text-slate-300"><Heart className="h-4 w-4 fill-rose-500 text-rose-400" /><span>{lives}</span></div>
        </div>
      </div>

      <nav aria-label="Primary navigation" className="relative z-10 flex items-center justify-center gap-0.5 border-t border-[#1E293B] bg-[#0B101E]/90 px-1 py-1 sm:gap-1 md:hidden">
        {NAV_ITEMS.map((item) => <NavLink key={item.to} to={item.to} className={navLinkClass}>{item.label}</NavLink>)}
        <div className="relative">
          <button type="button" onClick={() => setMoreOpen((open) => !open)} aria-expanded={moreOpen} className={`flex items-center gap-0.5 whitespace-nowrap rounded-xl px-2 py-1.5 text-[10px] font-extrabold uppercase tracking-wider transition-colors sm:gap-1 sm:px-3 sm:py-2 sm:text-xs ${moreOpen ? 'bg-[#1E293B]/80 text-[#FF9600]' : 'text-slate-300 hover:bg-[#1E293B]/50 hover:text-white'}`}>
            More <ChevronDown className={`h-3 w-3 transition-transform sm:h-3.5 sm:w-3.5 ${moreOpen ? 'rotate-180' : ''}`} />
          </button>
          {moreOpen && <div className="absolute right-0 top-full mt-2 flex min-w-40 flex-col rounded-2xl border border-slate-700 bg-[#0E1628] p-2 shadow-2xl sm:min-w-44">
            {isAuthenticated && <button type="button" onClick={signOut} className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-xs font-extrabold uppercase tracking-wider text-slate-300 hover:bg-[#1E293B] hover:text-white"><LogOut className="h-4 w-4" /> Logout</button>}
            {MORE_ITEMS.map((item) => <NavLink key={item.to} to={item.to} onClick={closeMenus} className={`${navLinkClass({ isActive: false })} block`}>{item.label}</NavLink>)}
            {!isAuthenticated && <Link to="/login" onClick={closeMenus} className="block rounded-xl px-3 py-2 text-xs font-extrabold uppercase tracking-wider text-slate-300 hover:bg-[#1E293B] hover:text-white">Sign In</Link>}
          </div>}
        </div>
      </nav>
      {isAuthenticated && user && <StreakStatusDialog open={streakDialogOpen} onClose={() => setStreakDialogOpen(false)} />}
    </header>
  );
}
