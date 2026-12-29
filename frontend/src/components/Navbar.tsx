import { Flame, LogOut, Menu, Moon, Snowflake, Sun, X } from 'lucide-react';
import { useState } from 'react';
import { Link, NavLink, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/useAuth';
import { useTheme } from '../context/useTheme';
import { CharacterArt } from './CharacterArt';
import { RetroCoinAnimation } from './LottieWidgets';
import { RiveMascot } from './RiveMascot';
import { StreakStatusDialog } from './StreakStatusDialog';

const NAV_ITEMS = [
  { to: '/dashboard', label: 'Quest' },
  { to: '/evolution', label: 'Evolution', authOnly: true },
  { to: '/practice', label: 'Practice' },
  { to: '/leaderboard', label: 'Leaderboard' },
  { to: '/events', label: 'Events' },
  { to: '/community', label: 'Community' },
];

export function Navbar() {
  const { user, isAuthenticated, logout } = useAuth();
  const { isLight, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [streakDialogOpen, setStreakDialogOpen] = useState(false);

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `relative px-3 py-2 rounded-xl text-xs font-extrabold uppercase tracking-wider transition-colors ${
      isActive
        ? 'text-[#FF9600] bg-[#1E293B]/80'
        : 'text-slate-300 hover:text-white hover:bg-[#1E293B]/50'
    }`;

  const visibleLinks = NAV_ITEMS.filter((item) => !item.authOnly || isAuthenticated);

  return (
    <header className="sticky top-0 z-40 border-b-2 border-[#1E293B] bg-[#0B101E]/95 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
        {/* Left: Interactive Penguin Mascot + Brand Wordmark */}
        <Link
          to="/"
          className="group flex items-center gap-2.5 rounded-xl pr-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-[#FF9600]"
        >
          <div className="flex h-10 w-10 items-center justify-center rounded-xl border-2 border-[#FF9600]/40 bg-[#131F24] transition-transform group-hover:scale-105">
            <RiveMascot size={36} interactive={false} />
          </div>
          <div className="flex items-center gap-2">
            <span className="font-silkscreen text-xl font-bold tracking-wider text-white">
              Pyrex
            </span>
          </div>
        </Link>

        {/* Center Navigation Links */}
        <nav aria-label="Primary navigation" className="hidden items-center gap-1 lg:flex">
          {visibleLinks.map((item) => (
            <NavLink key={item.to} to={item.to} className={navLinkClass}>
              {item.label}
            </NavLink>
          ))}
        </nav>

        {/* Right: Theme Toggle + Auth CTA or Authenticated Stats */}
        <div className="flex items-center gap-2 sm:gap-2.5">
          <button
            type="button"
            onClick={toggleTheme}
            title={isLight ? 'Switch to Dark Mode' : 'Switch to Light Mode'}
            aria-label={isLight ? 'Switch to Dark Mode' : 'Switch to Light Mode'}
            className="btn-3d rounded-xl border-2 border-[#37464F] border-b-4 bg-[#131F24] p-2 text-slate-300 hover:text-white active:border-b-2"
          >
            {isLight ? (
              <Moon className="h-4 w-4 text-[#1CB0F6]" />
            ) : (
              <Sun className="h-4 w-4 text-[#FF9600]" />
            )}
          </button>
          {isAuthenticated && user ? (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setStreakDialogOpen(true)}
                data-testid="navbar-streak-button"
                title="Open Daily Streak & Freeze Vault"
                aria-label={`Daily streak: ${user.streak} days. Open streak details`}
                className={`flex items-center gap-1 rounded-xl border-2 px-2.5 py-1.5 text-xs font-extrabold tabular-nums transition-colors ${
                  user.streak_status === 'freeze_protected'
                    ? 'border-[#1CB0F6]/70 bg-[#151E28] text-sky-200 hover:border-[#1CB0F6]'
                    : user.qualified_today
                      ? 'border-[#58CC02]/60 bg-[#142913] text-[#89E219] hover:border-[#58CC02]'
                      : 'border-[#37464F] bg-[#131F24] text-[#FF9600] hover:border-[#FF9600]'
                }`}
              >
                {user.streak_status === 'freeze_protected' ? (
                  <Snowflake className="h-4 w-4 text-[#1CB0F6]" />
                ) : (
                  <Flame className="h-4 w-4 fill-current" />
                )}
                <span>{user.streak}</span>
              </button>

              <Link
                to="/evolution"
                title="Total Experience Points & Evolution"
                className="flex items-center gap-1 rounded-xl border-2 border-[#37464F] bg-[#131F24] px-2.5 py-1 font-sans text-xs font-extrabold tabular-nums text-[#1CB0F6] hover:border-[#1CB0F6]"
              >
                <RetroCoinAnimation size={20} />
                <span>{user.xp} XP</span>
              </Link>

              <Link
                to="/evolution"
                className="hidden items-center gap-2 rounded-xl border-2 border-[#37464F] bg-[#131F24] px-2 py-1 text-xs font-bold text-slate-100 hover:border-[#FF9600] sm:flex"
              >
                <CharacterArt
                  characterClass={user.character_class}
                  stage={user.evolution_stage}
                  equippedCosmetics={user.equipped_cosmetics}
                  size={26}
                />
                <span className="max-w-[84px] truncate">{user.username}</span>
                <span className="rounded bg-[#FF9600]/20 px-1.5 py-0.5 font-sans text-[10px] font-extrabold tabular-nums text-[#FF9600]">
                  L{user.character_level}
                </span>
              </Link>

              <button
                type="button"
                onClick={() => {
                  logout();
                  navigate('/');
                }}
                title="Sign out"
                aria-label="Sign out"
                className="btn-3d rounded-xl border-2 border-[#37464F] border-b-4 bg-[#131F24] p-2 text-slate-300 hover:text-white active:border-b-2"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          ) : (
            <Link
              to="/login"
              className="btn-3d inline-flex items-center justify-center rounded-2xl border-b-4 border-[#CC7700] bg-[#FF9600] px-4 py-2 text-xs font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 active:border-b-0"
            >
              Sign In
            </Link>
          )}

          {/* Mobile Menu Toggle */}
          <button
            type="button"
            onClick={() => setMobileOpen((o) => !o)}
            aria-label={mobileOpen ? 'Close navigation menu' : 'Open navigation menu'}
            aria-expanded={mobileOpen}
            className="rounded-xl border border-slate-700 bg-[#131F24] p-2 text-slate-300 hover:text-white lg:hidden"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {/* Mobile Navigation Drawer */}
      {mobileOpen && (
        <nav
          aria-label="Mobile navigation"
          className="border-t border-[#1E293B] bg-[#0E1628] px-4 py-3 lg:hidden"
        >
          <div className="grid grid-cols-2 gap-2">
            {visibleLinks.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                onClick={() => setMobileOpen(false)}
                className={navLinkClass}
              >
                {item.label}
              </NavLink>
            ))}
          </div>
        </nav>
      )}

      {isAuthenticated && user && (
        <StreakStatusDialog
          open={streakDialogOpen}
          onClose={() => setStreakDialogOpen(false)}
        />
      )}
    </header>
  );
}
